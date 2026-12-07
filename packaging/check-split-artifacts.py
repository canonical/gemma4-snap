"""Verify finalized squashfs payloads without extracting a merged weights file."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path


def output(*args):
    return subprocess.check_output(["unsquashfs", *map(str, args)])


def check(directory):
    snap, = directory.glob("*.snap")
    manifest = json.loads(output("-cat", snap, "split-models/gemma4-12b-ov.json"))
    components = {}
    sizes = {str(f["size"]).encode() for f in manifest["files"]}
    for image in [snap, *directory.glob("*.comp")]:
        if image != snap:
            if image.stat().st_size >= 5_000_000_000:
                raise ValueError(f"{image}: exceeds component delivery limit")
            name = image.stem.split("+", 1)[1].split("_", 1)[0]
            if name in components:
                raise ValueError(f"duplicate {name}")
            components[name] = image
        for line in output("-lln", image).splitlines():
            fields = line.split()
            if line.startswith(b"-") and fields[2] in sizes:
                raise ValueError(f"{image}: contains an original-sized weights file: {line!r}")
    for spec in manifest["files"]:
        full = hashlib.sha256()
        total = 0
        for chunk in spec["chunks"]:
            part = hashlib.sha256()
            size = 0
            image = components[chunk["component"]]
            with subprocess.Popen(["unsquashfs", "-cat", image, chunk["path"]],
                                  stdout=subprocess.PIPE) as proc:
                while buf := proc.stdout.read(1 << 20):
                    full.update(buf)
                    part.update(buf)
                    size += len(buf)
                if proc.wait() or (size, part.hexdigest()) != (chunk["size"], chunk["sha256"]):
                    raise ValueError(f"{image}: corrupt chunk")
            total += size
        if (total, full.hexdigest()) != (spec["size"], spec["sha256"]):
            raise ValueError(f"{spec['name']}: packed contents differ from source")
        print(f"{spec['name']}: verified {total} bytes, SHA-256 {full.hexdigest()}")


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd())
