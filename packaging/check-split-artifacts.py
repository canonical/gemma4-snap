"""Verify finalized squashfs payloads without extracting a merged weights file."""

import hashlib
import subprocess
import sys
from pathlib import Path


WEIGHTS = "openvino_language_model.bin"
SIZE = 6_886_193_364
SHA256 = "7a0af416fb375f25aa9e4d5a4d4240c5e07a0b8c572ae4b096e463607c9a54c6"


def output(*args):
    return subprocess.check_output(["unsquashfs", *map(str, args)])


def check(directory):
    snap, = directory.glob("*.snap")
    components = {}
    files = {}
    for image in [snap, *directory.glob("*.comp")]:
        check_filename = image == snap
        if image != snap:
            if image.stat().st_size >= 5_000_000_000:
                raise ValueError(f"{image}: exceeds component delivery limit")
            name = image.stem.split("+", 1)[1].split("_", 1)[0]
            if name in components:
                raise ValueError(f"duplicate {name}")
            components[name] = image
            # E4B has its own (smaller) file with the same basename.
            check_filename = name.startswith("model-12b-int4-ov-")
        files[image] = {}
        for line in output("-lln", image).decode().splitlines():
            if not line.startswith("-"):
                continue
            _, _, size, _, _, path = line.split(maxsplit=5)
            path = path.removeprefix("squashfs-root/")
            if int(size) == SIZE or (check_filename and Path(path).name == WEIGHTS):
                raise ValueError(f"{image}: contains unsplit weights: {path}")
            files[image][path] = int(size)

    full = hashlib.sha256()
    for index in (1, 2):
        name = f"model-12b-int4-ov-{index}-of-2"
        if name not in components:
            raise ValueError(f"missing component: {name}")
        image = components[name]
        shard = f"openvino_language_model-{index:05d}-of-00002.bin"
        if files[image].get(shard) != SIZE // 2:
            raise ValueError(f"{image}: missing or wrong-sized {shard}")
        if index == 2 and files[image].keys() != {shard, "meta/component.yaml"}:
            raise ValueError(f"{image}: expected only the second shard and component metadata")
        with subprocess.Popen(["unsquashfs", "-cat", image, shard],
                              stdout=subprocess.PIPE) as proc:
            while buf := proc.stdout.read(1 << 20):
                full.update(buf)
            if proc.wait():
                raise ValueError(f"{image}: could not read {shard}")

    if full.hexdigest() != SHA256:
        raise ValueError(f"{WEIGHTS}: packed contents differ from source")
    print(f"{WEIGHTS}: verified {SIZE} bytes, SHA-256 {SHA256}")


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd())
