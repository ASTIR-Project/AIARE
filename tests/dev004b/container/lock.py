"""Produce a platform-specific lock from the resolver's wheel set."""
import hashlib
import re
import sys
from pathlib import Path

wheels = {}
for path in Path(sys.argv[1]).iterdir():
    if path.is_symlink() or not path.is_file() or not re.fullmatch(r"[\w.+!-]+\.whl", path.name):
        raise SystemExit("Unexpected wheelhouse entry")
    package, version, *_ = path.name.split("-")
    name = package.lower().replace("_", "-")
    if name in wheels:
        raise SystemExit(f"Duplicate wheel for {name}")
    data = path.read_bytes()
    wheels[name] = f"{name}=={version} --hash=sha256:{hashlib.sha256(data).hexdigest()}"
    if len(sys.argv) == 3:
        (Path(sys.argv[2]) / path.name).write_bytes(data)
    print(path.name, file=sys.stderr)
pins = {line.split()[0] for line in wheels.values()}
if not set(Path("requirements.in").read_text().splitlines()) <= pins:
    raise SystemExit("Direct dependency mismatch")
for name in sorted(wheels):
    print(wheels[name])
