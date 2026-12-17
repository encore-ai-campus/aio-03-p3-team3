"""Resolve GitHub Actions deployment settings and deliver a release over SSM."""

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / ".github" / "nsp-deploy.json"
SETTINGS = {
    "NSP_AWS_ROLE_ARN": r"arn:aws(?:-[a-z]+)*:iam::[0-9]{12}:role/[A-Za-z0-9+=,.@_/-]+",
    "NSP_AWS_REGION": r"[a-z]{2}(?:-[a-z]+)+-[0-9]+",
    "NSP_BUCKET": r"(?=.{3,63}$)(?!.*\.\.)[a-z0-9][a-z0-9.-]*[a-z0-9]",
    "NSP_INSTANCE_ID": r"i-(?:[0-9a-f]{8}|[0-9a-f]{17})",
}
RUNNING = {"Pending", "InProgress", "Delayed", "Cancelling"}
EXECUTION_SECONDS = 660


def settings(config=CONFIG, environ=os.environ):
    defaults = json.loads(config.read_text(encoding="utf-8")) if config.is_file() else {}
    if not isinstance(defaults, dict):
        raise ValueError("Deployment configuration must be a JSON object.")
    resolved = {}
    missing, invalid = [], []
    for name, pattern in SETTINGS.items():
        value = environ.get(name) or defaults.get(name)
        if value is None or value == "":
            missing.append(name)
        elif not isinstance(value, str) or not re.fullmatch(pattern, value):
            invalid.append(name)
        else:
            resolved[name] = value
    if missing or invalid:
        errors = []
        if missing:
            errors.append("Missing deployment settings: " + ", ".join(missing))
        if invalid:
            errors.append("Invalid deployment settings: " + ", ".join(invalid))
        raise ValueError(". ".join(errors) + ". Supply GitHub repository variables or .github/nsp-deploy.json.")
    return resolved


def write_actions_file(name, values):
    if filename := os.environ.get(name):
        with Path(filename).open("a", encoding="utf-8", newline="\n") as target:
            for key, value in values.items():
                target.write(f"{key}={value}\n")


def aws(region, *args, timeout=30):
    return subprocess.run(
        ["aws", *args, "--region", region, "--no-cli-pager", "--output", "json"],
        check=True, capture_output=True, text=True, encoding="utf-8", timeout=timeout,
    )


def ec2_script(region, bucket, key, release, digest):
    uri = shlex.quote(f"s3://{bucket}/{key}")
    return f"""set -eu
umask 077
printf '%s\\n' NSP_STAGE=prepare
test -s /opt/nsp/.env
work=$(mktemp -d /tmp/nsp-release.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
aws s3 cp {uri} release.tar.gz --region {shlex.quote(region)} --only-show-errors
printf '%s  release.tar.gz\\n' {shlex.quote(digest)} | sha256sum --check --status
tar --extract --gzip --file=release.tar.gz --no-same-owner --no-same-permissions
python3 deploy.py {shlex.quote(release)}
"""


def wait_for_command(region, instance, command_id):
    deadline = time.monotonic() + EXECUTION_SECONDS + 90
    while time.monotonic() < deadline:
        try:
            result = aws(region, "ssm", "get-command-invocation",
                         "--command-id", command_id, "--instance-id", instance)
        except subprocess.CalledProcessError as error:
            # Invocation records may take a few seconds to appear after SendCommand.
            if "InvocationDoesNotExist" not in (error.stderr or ""):
                raise
        else:
            details = json.loads(result.stdout)
            if details["Status"] not in RUNNING:
                return details
        time.sleep(5)
    raise RuntimeError(f"Timed out waiting for SSM command {command_id}.")


def deploy(config, release, archive):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", release):
        raise ValueError("Invalid release name.")
    region, bucket, instance = (config[name] for name in (
        "NSP_AWS_REGION", "NSP_BUCKET", "NSP_INSTANCE_ID",
    ))
    key = f"releases/{release}.tar.gz"
    archive = archive.resolve(strict=True)
    with archive.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    outputs = {"stage": "upload", "rollback": "not_attempted"}
    try:
        aws(region, "s3api", "put-object", "--bucket", bucket, "--key", key,
            "--body", str(archive), "--server-side-encryption", "AES256",
            "--if-none-match", "*", timeout=480)
        outputs["stage"] = "ssm"
        parameters = {
            "commands": [ec2_script(region, bucket, key, release, digest)],
            "executionTimeout": [str(EXECUTION_SECONDS)],
        }
        submission = aws(region, "ssm", "send-command", "--instance-ids", instance,
                         "--document-name", "AWS-RunShellScript", "--timeout-seconds", "60",
                         "--comment", f"NSP release {release}", "--parameters", json.dumps(parameters))
        command_id = json.loads(submission.stdout)["Command"]["CommandId"]
        print(f"SSM command {command_id}", flush=True)
        result = wait_for_command(region, instance, command_id)
        lines = result.get("StandardOutputContent", "").splitlines()
        # Preserve the original stage on rollback and avoid logging server output or secrets.
        for line in lines:
            if re.fullmatch(r"NSP_STAGE=(prepare|deploy|health)", line):
                outputs["stage"] = line.partition("=")[2]
            elif re.fullmatch(r"NSP_ROLLBACK=(restored|failed|no_previous)", line):
                outputs["rollback"] = line.partition("=")[2]
        if result["Status"] != "Success" or f"NSP_RELEASE_OK={release}" not in lines:
            raise RuntimeError(f"SSM command {command_id} did not confirm deployment (status {result['Status']}).")
        outputs["stage"] = "complete"
        print(f"Release {release} deployed.")
    finally:
        write_actions_file("GITHUB_OUTPUT", outputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("configure")
    delivery = subcommands.add_parser("deploy")
    delivery.add_argument("release")
    delivery.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        config = settings()
        if args.command == "configure":
            write_actions_file("GITHUB_ENV", config)
            print("Deployment settings validated.")
        else:
            deploy(config, args.release, args.archive)
    except subprocess.CalledProcessError as error:
        # AWS CLI stderr often names resources. Log the API error type and keep credentials out.
        match = re.search(r"An error occurred \(([A-Za-z0-9_.-]+)\)", error.stderr or "")
        reason = match[1] if match else f"exit code {error.returncode}"
        print(f"AWS CLI {error.cmd[1]} {error.cmd[2]} failed ({reason}).", file=sys.stderr)
        return 1
    except subprocess.TimeoutExpired as error:
        print(f"AWS CLI {error.cmd[1]} {error.cmd[2]} timed out.", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
