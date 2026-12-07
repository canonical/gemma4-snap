#!/usr/bin/python3
"""Own a read-only model view for precisely the lifetime of the engine."""

import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys


def probe(model):
    manifest = json.loads((Path(os.environ["SNAP"]) / "split-models" / f"{model}.json").read_bytes())
    for spec in manifest["files"]:
        with (Path(os.environ["MODEL_PATH"]) / spec["name"]).open("rb") as view:
            if os.fstat(view.fileno()).st_size != spec["size"]:
                raise ValueError(f"{view.name}: wrong size")
            end = 0
            for chunk in spec["chunks"]:
                path = Path(os.environ["SNAP_COMPONENTS"]) / chunk["component"] / chunk["path"]
                with path.open("rb") as backing:
                    first = backing.read(1)
                    if end:
                        view.seek(end - 1)
                        if view.read(2) != last + first:
                            raise ValueError(f"{view.name}: mismatch at boundary {end}")
                    backing.seek(-1, os.SEEK_END)
                    last = backing.read(1)
                end += chunk["size"]
            view.seek(end - 1)
            if view.read(2) != last:
                raise ValueError(f"{view.name}: mismatch at EOF")


def run():
    model = os.environ["SPLIT_OV_MODEL"]
    with socket.socket(socket.AF_UNIX) as lease:
        signal.alarm(30)
        lease.connect(str(Path(os.environ["SNAP_DATA"]) / "model-fs.sock"))
        with lease.makefile("rb") as response:
            status = response.readline(4096)
        if status != b"ready\n":
            raise RuntimeError(status.decode().strip() or "model-fs exited before mount")
        probe(model)
        signal.alarm(0)
        # The child retains the lease even if the supervisor is killed during shutdown.
        with subprocess.Popen(sys.argv[1:], pass_fds=(lease.fileno(),)) as child:
            signal.signal(signal.SIGTERM, lambda *_: child.terminate())
            with os.fdopen(os.pidfd_open(child.pid), "rb", buffering=0) as pidfd:
                ready, _, _ = select.select([lease, pidfd], [], [])
            if pidfd not in ready:
                child.kill()
                raise RuntimeError("model-fs disconnected during inference; stopping OVMS")
            return child.wait()


if __name__ == "__main__":
    try:
        def timeout(*_):
            raise TimeoutError("timed out waiting for model-fs and boundary reads")

        signal.signal(signal.SIGALRM, timeout)
        sys.exit(run())
    except (OSError, ValueError, RuntimeError) as err:
        sys.exit(f"{os.environ['SPLIT_OV_MODEL']} revision {os.environ['SNAP_REVISION']}: {err}")
