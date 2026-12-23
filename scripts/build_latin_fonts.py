"""Regenerate the static Figtree weights in assets/fonts.

Why: the upstream variable Figtree[wght].ttf defaults to its Light instance,
so Qt would render every weight Light (see build_cjk_fonts.py for the same
problem with Noto Sans SC). Static files give Qt real weights.

Usage (needs `pip install fonttools`):
    python scripts/build_latin_fonts.py <Figtree[wght].ttf> assets/fonts
"""
import sys
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

src_font, out_dir = sys.argv[1], Path(sys.argv[2])
WEIGHTS = {"Regular": 400, "Medium": 500, "SemiBold": 600, "Bold": 700}

for style, weight in WEIGHTS.items():
    font = instancer.instantiateVariableFont(
        TTFont(src_font), {"wght": weight}, updateFontNames=False, static=True)
    name = font["name"]
    ribbi = style in ("Regular", "Bold")
    for record in list(name.names):
        if record.nameID in (1, 2, 3, 4, 6, 16, 17, 25):
            name.removeNames(nameID=record.nameID)
    for name_id, value in {
            1: "Figtree" if ribbi else f"Figtree {style}",
            2: style if ribbi else "Regular",
            3: f"Figtree-{style};static",
            4: f"Figtree {style}",
            6: f"Figtree-{style}",
            16: "Figtree",
            17: style}.items():
        name.setName(value, name_id, 3, 1, 0x409)
    os2 = font["OS/2"]
    os2.usWeightClass = weight
    os2.fsSelection = (os2.fsSelection & ~0b1100001) | (
        0b100000 if style == "Bold" else 0b1000000)
    font["head"].macStyle = 1 if style == "Bold" else 0
    out = out_dir / f"Figtree-{style}.ttf"
    font.save(str(out))
    print(out.name, out.stat().st_size, "bytes")
