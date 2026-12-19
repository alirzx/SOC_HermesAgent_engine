"""Authenticated discovery readiness only. Does not spend a model attempt."""

import json
import os
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

from .contract import PROFILES


def main():
    key = Path(os.environ["SOC_ENGINE_KEY_FILE"]).read_text().strip()
    req = Request("http://127.0.0.1:8097/v1/capabilities", headers={"Authorization": "Bearer " + key})
    with build_opener(ProxyHandler({})).open(req, timeout=3) as response:
        caps = json.load(response)
    if caps["soc"] != {"version": "soc.execution.v1", "profiles": sorted(PROFILES), "synthetic": True}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
