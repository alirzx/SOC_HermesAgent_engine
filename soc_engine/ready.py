"""Authenticated discovery readiness only. Does not spend a model attempt."""

import json
import os
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

from . import v2
from .contract import PROFILES


def main():
    key = Path(os.environ["SOC_ENGINE_KEY_FILE"]).read_text(encoding="ascii").strip()
    req = Request(
        "http://127.0.0.1:8097/v1/capabilities",
        headers={"Authorization": "Bearer " + key},
    )
    with build_opener(ProxyHandler({})).open(req, timeout=3) as response:
        caps = json.load(response)
    if caps.get("auth") != {"type": "bearer", "required": True}:
        raise SystemExit(1)
    if caps.get("soc_v2") != {
        "version": v2.VERSION,
        "profiles": sorted(v2.PROFILES),
        "synthetic": True,
    }:
        raise SystemExit(1)
    if caps["soc"] != {
        "version": "soc.execution.v1",
        "profiles": sorted(PROFILES),
        "synthetic": True,
    }:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
