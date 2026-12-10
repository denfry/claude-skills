"""Print the CHANGELOG.md section for one version (used as GitHub release notes)."""

import re
import sys
from pathlib import Path

version = sys.argv[1]
text = (Path(__file__).resolve().parent.parent / "CHANGELOG.md").read_text(encoding="utf-8")
match = re.search(rf"^## \[?{re.escape(version)}\]?.*?\n(.*?)(?=^## |\Z)", text, re.M | re.S)
if not match:
    sys.exit(f"error: no CHANGELOG.md section for {version}")
print(match.group(1).strip())
