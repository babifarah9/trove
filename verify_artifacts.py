"""Verify the archived research files against SHA-256 checksums."""
from pathlib import Path
import hashlib

root = Path(__file__).resolve().parent
failures = []
count = 0
for line in (root / "SHA256SUMS.txt").read_text().splitlines():
    expected, name = line.split("  ", 1)
    path = root / name
    count += 1
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        failures.append(name)
if failures:
    raise SystemExit("Missing or modified files:\n" + "\n".join(failures))
print(f"Verified {count} archived files.")
