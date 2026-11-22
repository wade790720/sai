"""Rebuild ui/public/fonts/*.woff2 from the upstream variable fonts (SIL OFL 1.1).

Rebuild:
  python -m venv /tmp/fontenv && /tmp/fontenv/bin/pip install fonttools brotli
  Download from https://github.com/google/fonts/tree/06bfe0d62a98375cb09c942fa18e68bd32cff057/ofl
  (the google/fonts commit the shipped files were built from) into one folder:
    inter/Inter[opsz,wght].ttf -> Inter.ttf
    notosanstc/NotoSansTC[wght].ttf -> NotoSansTC.ttf
    jetbrainsmono/JetBrainsMono[wght].ttf -> JetBrainsMono.ttf
  /tmp/fontenv/bin/python ui/scripts/build-fonts.py <folder with the .ttf files>

Each font keeps weights 400-600 (the only ones the UI uses). Latin fonts keep Latin, punctuation, arrows, math.
Noto Sans TC keeps the Big5 level 1 and 2 characters (cp950, so the ETEN additions such as 裏 and 恒 are in), Bopomofo, CJK
punctuation, full-width forms and every character in ui/src and in the screenshot fixtures (scripts/ui_fixtures.py). A rarer character falls back to the system font.
"""
import io
import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

src = Path(sys.argv[1])
out = Path(__file__).resolve().parent.parent / "public" / "fonts"
out.mkdir(parents=True, exist_ok=True)

latin = set(range(0x20, 0x250)) | set(range(0x2000, 0x2070)) | set(range(0x20A0, 0x20C0)) | set(range(0x2190, 0x2200)) | set(range(0x2200, 0x2300)) | set(range(0x25A0, 0x2600))


def big5() -> set[int]:
    chars = set()
    for hi in range(0xA4, 0xFA):
        for lo in list(range(0x40, 0x7F)) + list(range(0xA1, 0xFF)):
            try:
                chars.add(ord(bytes([hi, lo]).decode("cp950")))
            except UnicodeDecodeError:
                pass
    return chars


def ui_chars() -> set[int]:
    chars = set()
    ui = Path(__file__).resolve().parent.parent
    files = [p for p in (ui / "src").rglob("*") if p.suffix in {".ts", ".tsx", ".css", ".json"} and p.is_file() and "generated" not in p.parts]
    for p in files + [ui.parent / "scripts" / "ui_fixtures.py"]:
        chars |= {ord(c) for c in p.read_text(encoding="utf8", errors="ignore") if ord(c) > 0x2FF}
    return chars


cjk = big5() | ui_chars() | set(range(0x3000, 0x3040)) | set(range(0x3100, 0x312F)) | set(range(0xFF00, 0xFFF0)) | set(range(0x2E80, 0x2E9A)) | latin

for name, chars in (("Inter", latin), ("JetBrainsMono", latin), ("NotoSansTC", cjk)):
    font = TTFont(src / f"{name}.ttf")
    font = instancer.instantiateVariableFont(font, {"wght": (400, 600)}, updateFontNames=True)
    if "opsz" in [a.axisTag for a in font["fvar"].axes]:
        font = instancer.instantiateVariableFont(font, {"opsz": 14}, updateFontNames=True)
    buf = io.BytesIO()
    font.save(buf)  # reload: subsetting a font the instancer just changed hits a lazy-table bug
    buf.seek(0)
    font = TTFont(buf)
    opts = subset.Options()
    opts.flavor = "woff2"
    opts.layout_features = ["*"]
    opts.notdef_outline = True
    sub = subset.Subsetter(opts)
    sub.populate(unicodes=chars)
    sub.subset(font)
    font.flavor = "woff2"
    font.save(out / f"{name}.woff2")
    print(name, (out / f"{name}.woff2").stat().st_size)
