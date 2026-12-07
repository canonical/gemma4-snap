#!/bin/bash
# Run in an isolated mount namespace with permission to mount /dev/fuse.
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
export SNAP="$work/snap" SNAP_DATA="$work/data" SNAP_COMPONENTS="$work/components"
export SPLIT_OV_MODEL=gemma4-12b-ov SNAP_REVISION=test MODEL_PATH="$work/layout"
mkdir -p "$SNAP/split-models" "$SNAP_DATA" "$SNAP_COMPONENTS" "$MODEL_PATH"
if [[ -z "${MODEL_FS_BIN:-}" ]]; then
    (cd "$repo/model-fs" && go build -o "$work/model-fs" .)
    MODEL_FS_BIN="$work/model-fs"
fi
python3 - "$repo" "$work" <<'PY'
import json, os, runpy, sys
from pathlib import Path
repo, work = map(Path, sys.argv[1:])
src = work / "weights.bin"
src.write_bytes(os.urandom(24579))
split = runpy.run_path(str(repo / "packaging/split-ov.py"))["split"]
file = split(src, Path(os.environ["SNAP_COMPONENTS"]), "piece", chunk_size=8192)
model = os.environ["SPLIT_OV_MODEL"]
(Path(os.environ["SNAP"]) / "split-models" / f"{model}.json").write_text(json.dumps({"files": [file]}))
(Path(os.environ["MODEL_PATH"]) / src.name).symlink_to(
    Path(os.environ["SNAP_DATA"]) / "model-views" / model / src.name)
PY
# No snapd in the isolated unit test namespace.
ln -s /bin/true "$work/snapctl"
systemd-socket-activate --listen="$SNAP_DATA/model-fs.sock" \
    -E SNAP -E SNAP_DATA -E SNAP_COMPONENTS -E SNAP_REVISION \
    -E PATH="$work:$PATH" "$MODEL_FS_BIN" &
server=$!
for ((i=0; i<100; i++)); do
    [[ -S "$SNAP_DATA/model-fs.sock" ]] && break
    sleep .05
done
python3 "$repo/scripts/split-server.py" python3 - "$work/weights.bin" <<'PY'
import concurrent.futures, hashlib, mmap, os, sys
from pathlib import Path
src = Path(sys.argv[1])
original = src.read_bytes()
with (Path(os.environ["MODEL_PATH"]) / src.name).open("rb") as view:
    with mmap.mmap(view.fileno(), 0, access=mmap.ACCESS_READ) as mapping:
        assert hashlib.sha256(mapping).digest() == hashlib.sha256(original).digest()
        def verify(off):
            assert os.pread(view.fileno(), 5, off) == original[off:off+5] == mapping[off:off+5]
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            list(pool.map(verify, [0, 8191, 8192, 16383, 16384, len(original)-1, len(original)] * 8))
PY
wait "$server"
if mountpoint -q "$SNAP_DATA/model-views/$SPLIT_OV_MODEL"; then
    echo "stale FUSE mount after consumer exit" >&2
    exit 1
fi
