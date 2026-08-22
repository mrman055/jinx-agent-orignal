"""One-shot Phase 1 extractor: pull JINX_INSTRUCTIONS into persona.py."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT = ROOT / "src" / "agent.py"


def main() -> None:
    src = AGENT.read_text(encoding="utf-8")
    mod = ast.parse(src)
    jinx = None
    for node in mod.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "JINX_INSTRUCTIONS":
                    jinx = ast.literal_eval(node.value)
                    break
        if jinx is not None:
            break

    if not jinx or "You are Jinx" not in jinx:
        raise SystemExit("Failed to extract JINX_INSTRUCTIONS")

    out = ROOT / "src" / "persona.py"
    out.write_text(
        '"""Jinx persona and operating-system instructions."""\n\n'
        f"JINX_INSTRUCTIONS = {jinx!r}\n",
        encoding="utf-8",
    )
    print(f"Wrote {out} ({len(jinx)} chars)")


if __name__ == "__main__":
    main()
