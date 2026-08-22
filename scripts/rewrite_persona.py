"""Rewrite persona.py using a readable triple-quoted string."""

from pathlib import Path

from src.persona import JINX_INSTRUCTIONS

out = Path("src/persona.py")
out.write_text(
    '"""Jinx persona and operating-system instructions."""\n\n'
    f'JINX_INSTRUCTIONS = """{JINX_INSTRUCTIONS}"""\n',
    encoding="utf-8",
)
print(f"Rewrote {out} ({len(JINX_INSTRUCTIONS)} chars)")
