"""Install before importing Hermes in disposable worker processes only."""

import sys


def offline(event, args):
    if event in {
        "socket.connect",
        "socket.getaddrinfo",
        "socket.sendto",
        "os.system",
        "subprocess.Popen",
    }:
        raise PermissionError("offline fixture")


if __name__ == "__main__":
    import runpy

    sys.addaudithook(offline)
    runpy.run_module("soc_engine.worker", run_name="__main__")
