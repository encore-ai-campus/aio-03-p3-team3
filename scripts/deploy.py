"""Run as root in an extracted NSP release on Linux, with /opt/nsp/.env in place."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path("/opt/nsp")
SOURCE = Path(__file__).resolve().parent


def run(*args, **options):
    return subprocess.run(args, check=True, **options)


def compose(directory, *args, **options):
    return run("docker", "compose", "--project-name", "nsp", "--env-file", str(ROOT / ".env"),
               "-f", str(directory / "compose.prod.yml"), *args,
               env=dict(os.environ, NSP_RELEASE=directory.name), **options)


def prepare(directory):
    # Keep credentials off both the process command line and the deployment log.
    model = compose(directory, "--profile", "localdb", "config", "--format", "json",
                    stdout=subprocess.PIPE)
    services = json.loads(model.stdout)["services"]
    domain = services["caddy"]["environment"]["NSP_DOMAIN"]
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", domain):
        raise ValueError("NSP_DOMAIN must be a hostname")
    db = urlsplit(services["backend"]["environment"]["DATABASE_URL"])
    if db.hostname == "postgres":
        password = services["postgres"]["environment"].get("POSTGRES_PASSWORD") or ""
        if not re.fullmatch(r"[a-zA-Z0-9._~-]+", password) or db.password != password:
            raise ValueError("Use a URL-safe POSTGRES_PASSWORD")
        compose(directory, "--profile", "localdb", "up", "-d", "--wait", "--wait-timeout", "60", "postgres")
    compose(directory, "up", "-d", "mailpit")
    return domain


def probe(domain, path):
    # One bounded request including TLS and the response body, with no retries.
    response = run("curl", "-fsS", "--max-time", "5", "--resolve",
                   f"{domain}:443:127.0.0.1", f"https://{domain}{path}", stdout=subprocess.PIPE)
    if path == "/health":
        if json.loads(response.stdout).get("status") != "ok":
            raise RuntimeError("API is not ready")
    elif response.stdout.strip() != b"ok":
        raise RuntimeError("Streamlit is not ready")


def activate(directory, domain):
    # Wait for startup separately from the 5-second HTTP response deadline.
    compose(directory, "up", "-d", "--no-build", "backend", "frontend", "caddy")
    for service, port in (("backend", 8000), ("frontend", 8501)):
        compose(directory, "exec", "-T", service, "python", "-c", f"""
import socket, time
for _ in range(100):
    try:
        socket.create_connection(('127.0.0.1', {port}), timeout=1).close()
        break
    except OSError:
        time.sleep(0.3)
else:
    raise SystemExit(1)
""", timeout=40)
    # On the first install Caddy may still be obtaining its certificate.
    run("curl", "-sS", "-o", "/dev/null", "--max-time", "4", "--retry", "15", "--retry-delay", "2",
        "--retry-all-errors", "--retry-max-time", "60", "--resolve", f"{domain}:443:127.0.0.1",
        f"https://{domain}/", timeout=70)
    print("NSP_STAGE=health", flush=True)
    probe(domain, "/health")
    probe(domain, "/_stcore/health")
    compose(directory, "up", "-d", "--no-build", "scheduler")
    if "scheduler" not in compose(directory, "ps", "--status", "running", "--services",
                                  stdout=subprocess.PIPE, text=True).stdout.splitlines():
        raise RuntimeError("Scheduler is not running")


def deploy(release):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", release):
        raise ValueError("Invalid release")
    current = ROOT / "current"
    previous = current.resolve(strict=True) if current.is_symlink() else None
    if previous and previous.name == release:
        raise ValueError("Use a new release name")
    print("NSP_STAGE=deploy", flush=True)
    directory = ROOT / "releases" / release
    directory.mkdir(parents=True, exist_ok=True)
    for filename in ("compose.prod.yml", "Caddyfile", "deploy.py"):
        shutil.copyfile(SOURCE / filename, directory / filename)
    image = f"nsp-app:{release}"
    if (SOURCE / "image.tar").is_file():
        run("docker", "load", "--input", str(SOURCE / "image.tar"))
        run("docker", "image", "inspect", image, stdout=subprocess.DEVNULL)
    else:
        run("docker", "build", "-t", image, str(SOURCE))
    domain = prepare(directory)
    try:
        if previous:
            compose(previous, "stop", "scheduler")
        activate(directory, domain)
        pointer = ROOT / ".next"
        pointer.unlink(missing_ok=True)
        pointer.symlink_to(directory, target_is_directory=True)
        pointer.replace(current)
    except Exception:
        if previous:
            print("NSP_STAGE=rollback", flush=True)
            try:
                activate(previous, domain)
            except Exception:
                print("NSP_ROLLBACK=failed", flush=True)
                raise
            print("NSP_ROLLBACK=restored", flush=True)
        else:
            print("NSP_ROLLBACK=no_previous", flush=True)
            compose(directory, "stop", "scheduler", "caddy", "frontend", "backend")
        raise
    print(f"NSP_RELEASE_OK={release}", flush=True)


if __name__ == "__main__":
    import fcntl
    with (ROOT / "deployment.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        deploy(sys.argv[1])
