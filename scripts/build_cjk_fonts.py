"""Regenerate the static Noto Sans SC weights in assets/fonts.

Why: the upstream variable NotoSansSC[wght].ttf defaults to its Thin instance
(wght=100, nameID 1 "Noto Sans SC Thin"). Qt registers only that single face,
so every Chinese label rendered Thin at weights 400-600 and was synthetically
emboldened at 700. Static Regular/Medium/SemiBold/Bold files give Qt real
weights on every platform and font engine.

The glyph set is GB2312 + Big5 level 1 + Latin/punctuation + every non-ASCII
character used in src/*.py (about 10.7k code points, ~3.3 MB per weight).
Rarer characters, e.g. in Clash node names, fall back to Microsoft YaHei UI.

Usage (needs `pip install fonttools`):
    python scripts/build_cjk_fonts.py <NotoSansSC[wght].ttf> src assets/fonts
"""
import glob, sys
from pathlib import Path
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer
from fontTools import subset

src_font, src_dir, out_dir = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
WEIGHTS = {"Regular": 400, "Medium": 500, "SemiBold": 600, "Bold": 700}

chars = set(chr(c) for c in range(0x20, 0x7F))
chars |= set(chr(c) for c in range(0xA0, 0x180))          # Latin-1 + Latin Ext-A
for rng in ((0x2000, 0x206F), (0x2190, 0x21FF), (0x2200, 0x22FF), (0x2460, 0x24FF),
            (0x2500, 0x257F), (0x25A0, 0x25FF), (0x3000, 0x303F), (0xFF00, 0xFFEF)):
    chars |= set(chr(c) for c in range(rng[0], rng[1] + 1))
for hi in range(0xA1, 0xF8):                              # GB2312 (simplified)
    for lo in range(0xA1, 0xFF):
        try: chars.add(bytes([hi, lo]).decode("gb2312"))
        except UnicodeDecodeError: pass
for hi in range(0xA4, 0xC7):                              # Big5 level 1 (common traditional)
    for lo in list(range(0x40, 0x7F)) + list(range(0xA1, 0xFF)):
        try: chars.add(bytes([hi, lo]).decode("big5"))
        except UnicodeDecodeError: pass
for path in glob.glob(str(src_dir / "*.py")):              # every UI string
    chars |= {c for c in Path(path).read_text(encoding="utf-8") if ord(c) > 0x7F}
chars.discard("﻿")
unicodes = sorted(ord(c) for c in chars)

for style, weight in WEIGHTS.items():
    font = instancer.instantiateVariableFont(
        TTFont(src_font), {"wght": weight}, updateFontNames=False, static=True)
    opts = subset.Options()
    opts.layout_features = ["*"]
    opts.name_IDs = ["*"]; opts.name_languages = ["*"]; opts.notdef_outline = True
    opts.hinting = False; opts.desubroutinize = True
    sub = subset.Subsetter(opts); sub.populate(unicodes=unicodes); sub.subset(font)
    name = font["name"]
    ribbi = style in ("Regular", "Bold")
    for rec in list(name.names):
        if rec.nameID in (1, 2, 3, 4, 6, 16, 17):
            name.removeNames(nameID=rec.nameID)
    name.setName("Noto Sans SC", 1, 3, 1, 0x409)
    name.setName(style if ribbi else "Regular", 2, 3, 1, 0x409)
    name.setName(f"NotoSansSC-{style};subset", 3, 3, 1, 0x409)
    name.setName(f"Noto Sans SC {style}", 4, 3, 1, 0x409)
    name.setName(f"NotoSansSC-{style}", 6, 3, 1, 0x409)
    name.setName("Noto Sans SC", 16, 3, 1, 0x409)
    name.setName(style, 17, 3, 1, 0x409)
    if not ribbi:
        name.setName(f"Noto Sans SC {style}", 1, 3, 1, 0x409)
    os2 = font["OS/2"]; os2.usWeightClass = weight
    os2.fsSelection = (os2.fsSelection & ~0b1100001) | (0b100000 if style == "Bold" else 0b1000000)
    font["head"].macStyle = 1 if style == "Bold" else 0
    out = out_dir / f"NotoSansSC-{style}.ttf"
    font.save(str(out))
    print(out.name, round(out.stat().st_size / 1e6, 2), "MB", len(unicodes), "codepoints")
