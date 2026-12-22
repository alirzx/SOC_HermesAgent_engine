"""Authenticated discovery readiness only. Does not spend a model attempt."""

import json
import logging
import os
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

from . import local_model, v2
from .audit import emit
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
        raise ValueError
    if os.getenv("SOC_ENGINE_MODE") == "operational":
        if (
            caps.get("soc_v2") != {"version": v2.VERSION, "profiles": sorted(v2.PROFILES), "provider": "soc"}
            or "soc" in caps
        ):
            raise ValueError
        return
    if local_model.enabled():
        if (
            caps.get("soc_v2")
            != {"version": v2.VERSION, "profiles": sorted(v2.PROFILES), "local_model": local_model.MODEL}
            or "soc" in caps
        ):
            raise ValueError
        return
    if caps.get("soc_v2") != {
        "version": v2.VERSION,
        "profiles": sorted(v2.PROFILES),
        "synthetic": True,
    }:
        raise ValueError
    if caps["soc"] != {
        "version": "soc.execution.v1",
        "profiles": sorted(PROFILES),
        "synthetic": True,
    }:
        raise ValueError


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        main()
    except Exception:
        emit("engine", "unready", error="discovery")
        raise SystemExit(1) from None
    emit("engine", "ready")
