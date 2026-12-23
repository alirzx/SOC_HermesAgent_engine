"""Verify the pinned input files and critical Linux runtime dependencies."""

import argparse
import hashlib
import json
import sqlite3
import sys
import tomllib
from importlib.metadata import version
from pathlib import Path

REVISION = "364f6582025d4c9c85690e1030924699f175b02d"
HASHES = {
    "pm/lock.json": "91464c72e13a1454abc02a3d09896eb68b341217f6374655cbb49981a350439f",
    "pyproject.toml": "abccc7f71381dd09d6e84d289194ddb9d0c6198a02eaef0351965b1ebb55018e",
    "uv.lock": "9487242e7781a47d94442e6b523512a92ef92deb3cddcaa087892ecc2f7b1e8f",
}
PACKAGES = ("openai", "pydantic", "psutil", "ruamel.yaml", "snowballstemmer", "aiohttp")


def verify(source_only=False, image=False):
    for name, digest in HASHES.items():
        if hashlib.sha256(Path(name).read_bytes()).hexdigest() != digest:
            raise SystemExit(f"unexpected {name}")
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
    lock = tomllib.loads(Path("uv.lock").read_text(encoding="utf-8"))
    locked = {(p["name"], p["version"]) for p in lock["package"]}
    if not source_only and (sys.version_info[:2] != (3, 14) or sqlite3.sqlite_version_info < (3, 51, 3)):
        raise SystemExit("use Python 3.14 and SQLite >= 3.51.3 for this image")
    for package in PACKAGES:
        (pin,) = [p.split(";")[0].split("==")[1] for p in project["dependencies"] if p.startswith(package + "==")]
        if (package.replace(".", "-"), pin) not in locked or (not source_only and version(package) != pin):
            raise SystemExit(f"dependency mismatch for {package}")
    if image:
        python = json.loads(Path("pm/lock.json").read_text())["packages"]["python"]["version"].split("+")[0]
        if sys.version_info[:3] != tuple(map(int, python.split("."))):
            raise SystemExit("unexpected PM Python version")
        if Path(sys.prefix) != Path("/opt/hermes/.venv"):
            raise SystemExit("unexpected interpreter environment")
        stamp = json.loads(Path("/opt/hermes/install-stamp.json").read_text())
        required = {
            "schemaVersion": 2,
            "branch": "v1.0.7",
            "commitDate": 1797570519,
            "commit": REVISION,
            "baseVersion": "1.0.7",
            "distance": 0,
            "distribution": "docker",
            "updateMechanism": "external",
            "pmRuntime": "/opt/hermes/pm-runtime",
        }
        if any(stamp.get(k) != v for k, v in required.items()) or stamp.get("dirty") is not False:
            raise SystemExit("unexpected installation stamp")
        provenance = json.loads(Path("/etc/hermes/image-provenance.json").read_text(encoding="utf-8"))
        if (
            provenance.get("image") != "nousresearch/hermes-agent"
            or provenance.get("version") != project["version"]
            or provenance.get("manager") != "docker"
            or provenance.get("schema") != 1
            or provenance.get("revision") != REVISION
            or provenance.get("deployment_kind") != "image"
        ):
            raise SystemExit("unexpected base image")
    print("verified source pins" if source_only else "verified runtime pins")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--source-only", action="store_true")
    group.add_argument("--image", action="store_true")
    verify(**vars(parser.parse_args()))
