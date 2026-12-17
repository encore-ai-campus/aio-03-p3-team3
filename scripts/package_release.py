"""Build a single immutable release for either CI or a manual EC2 installation."""
import argparse
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def package(release, archive, source=False):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", release):
        raise ValueError("Invalid release name")
    manifest = ["compose.prod.yml", "Caddyfile", "scripts/deploy.py"]
    if source:
        manifest += ["Dockerfile", ".dockerignore", "requirements.txt", ".streamlit/config.toml"]
        for pattern in ("backend/*.py", "frontend/*.py", "frontend/*.css"):
            manifest.extend(str(p.relative_to(ROOT).as_posix()) for p in ROOT.glob(pattern))
    else:
        subprocess.run(["docker", "build", "--platform", "linux/amd64", "-t", f"nsp-app:{release}", "."],
                       check=True, cwd=ROOT)
    with tarfile.open(archive, "w:gz", compresslevel=3) as package_file:
        for path in manifest:
            package_file.add(ROOT / path, "deploy.py" if path == "scripts/deploy.py" else path,
                             recursive=False)
        if not source:
            with tempfile.TemporaryDirectory() as directory:
                image = Path(directory) / "image.tar"
                subprocess.run(["docker", "save", "-o", str(image), f"nsp-app:{release}"], check=True)
                package_file.add(image, "image.tar")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release")
    parser.add_argument("archive", type=Path)
    parser.add_argument("--source", action="store_true", help="Build on the EC2 host instead.")
    args = parser.parse_args()
    package(args.release, args.archive, args.source)
