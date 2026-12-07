"""Make the pinned 12B chat template compatible with OVMS's minja parser."""

import re
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

path = Path(sys.argv[1])
template, joins = re.subn(r'"\n +"', "", path.read_text())
if joins != 2:
    raise ValueError(f"{path}: unexpected chat template; review minja compatibility")

# Replace the staged hard link instead of writing through it into the source.
with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
    temp = Path(output.name)
    try:
        output.write(template)
        output.flush()
        temp.chmod(path.stat().st_mode & 0o777)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
