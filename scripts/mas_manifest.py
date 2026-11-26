import hashlib
import json
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
files = {
    p.relative_to(root).as_posix(): hashlib.file_digest(p.open("rb"), "sha256").hexdigest()
    for p in sorted(root.rglob("*"))
    if p.is_file()
}
Path(sys.argv[2]).write_text(json.dumps(files, sort_keys=True), encoding="utf-8")
