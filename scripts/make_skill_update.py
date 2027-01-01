"""Writes a Skill update file for the built-in Skills of this checkout.

    PYTHONPATH=src python3 scripts/make_skill_update.py <changed> <out.clipenskill> --name 字卡判斷 --version 5.2.1 --notes "..."

<changed> is a folder laid out like src/clipen/skills/builtin that holds only the texts that changed.
"""

import argparse
from pathlib import Path

from clipen.skills import updates


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("changed", type=Path)
    parser.add_argument("out", type=Path)
    for name in ("--name", "--version", "--notes"):
        parser.add_argument(name, required=True)
    asked = parser.parse_args()
    files = {
        p.relative_to(asked.changed).as_posix(): p.read_text(encoding="utf-8") for p in asked.changed.rglob("*.md")
    }
    text = updates.build(files, name=asked.name, version=asked.version, notes=asked.notes)
    asked.out.write_text(text, encoding="utf-8")
    print(f"{asked.out}: {len(text.encode()) / 1024:.0f} KB, {len(files)} texts, for {updates.built_in_version()}")


if __name__ == "__main__":
    main()
