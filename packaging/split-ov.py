"""Prepare the pinned HF checkout for Snapcraft. Never stage the source weights."""

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import yaml

MODEL = "gemma4-12b-ov"
REVISION = "9351aefa5cef72b1405b224264a87d98588d4e15"
SPLIT = {
    "openvino_language_model.bin": (
        "model-12b-int4-ov-lang", 6886193364,
        "7a0af416fb375f25aa9e4d5a4d4240c5e07a0b8c572ae4b096e463607c9a54c6",
    ),
}


def split(source, dest, prefix, chunk_size=4 << 30):
    digest = hashlib.sha256()
    chunks = []
    with source.open("rb") as src:
        while block := src.read(min(chunk_size, 1 << 20)):
            component = f"{prefix}-{len(chunks) + 1:03}"
            path = dest / component / "chunk"
            path.parent.mkdir(parents=True, exist_ok=True)
            part = hashlib.sha256()
            size = 0
            with path.open("wb") as out:
                while block:
                    out.write(block)
                    part.update(block)
                    digest.update(block)
                    size += len(block)
                    block = src.read(min(chunk_size - size, 1 << 20))
            chunks.append(dict(component=component, path="chunk", size=size,
                               sha256=part.hexdigest()))
    return dict(name=source.name, size=sum(p["size"] for p in chunks),
                sha256=digest.hexdigest(), chunks=chunks)


def prepare(project, dest):
    source = project / "downloads" / MODEL
    layout = yaml.safe_load((project / "models" / MODEL / "model.yaml").read_text())
    inventory = {Path(path).name: entry["symlink"] for path, entry in layout["layout"].items()}
    if set(inventory) != {p.name for p in source.iterdir() if not p.name.startswith(".")}:
        raise ValueError(f"{source}: inventory differs from pinned model layout")
    files = []
    components = set()
    for name in inventory:
        src = source / name
        if name in SPLIT:
            prefix, size, sha = SPLIT[name]
            entry = split(src, dest, prefix)
            if (entry["size"], entry["sha256"]) != (size, sha):
                raise ValueError(f"{src}: not the pinned weights")
            files.append(entry)
            components.update(c["component"] for c in entry["chunks"])
        else:
            component = "model-12b-int4-ov"
            components.add(component)
            (dest / component).mkdir(exist_ok=True, parents=True)
            shutil.copyfile(src, dest / component / name)
    if components != set(layout["components"]):
        raise ValueError("prepared components differ from model.yaml")
    path = dest / "split-models" / f"{MODEL}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(revision=REVISION, files=files), indent=2) + "\n")
    # OVMS's minja rejects Jinja's implicit string concatenation in a tool
    # argument error message. Preserve the original and change only its spelling.
    template = (source / "chat_template.jinja").read_text()
    template, joins = re.subn(r'"\n +"', '', template)
    if joins != 2:
        raise ValueError("unexpected upstream chat template; review minja compatibility")
    path.with_suffix(".jinja").write_text(template)


if __name__ == "__main__":
    prepare(*map(Path, sys.argv[1:]))
