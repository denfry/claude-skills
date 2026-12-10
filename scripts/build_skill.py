"""Package a skill as a .skill archive for claude.ai / desktop / mobile upload.

    python scripts/build_skill.py                    # token-efficiency -> dist/
    python scripts/build_skill.py --skill NAME --out DIR

Upload surfaces run the skill body only, so the Claude Code-only parts (hooks, the
eval harness and its fixtures) are left out of the archive.
"""

import argparse
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {"hooks", "evals", "__pycache__", ".pytest_cache"}


def build(skill: str, out_dir: Path) -> Path:
    src = ROOT / "plugins" / skill / "skills" / skill
    if not (src / "SKILL.md").is_file():
        raise SystemExit(f"error: no SKILL.md at {src}")
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{skill}.skill"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(src.rglob("*")):
            rel = path.relative_to(src)
            if path.is_dir() or EXCLUDE_DIRS & set(rel.parts) or path.suffix == ".pyc":
                continue
            zf.write(path, Path(skill) / rel)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill", default="token-efficiency")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    target = build(args.skill, args.out)
    with zipfile.ZipFile(target) as zf:
        names = zf.namelist()
    print(f"built {target} ({len(names)} files)")
    for name in names:
        print(f"  {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
