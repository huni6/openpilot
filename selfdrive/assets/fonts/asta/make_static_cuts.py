"""Static Asta Sans cuts for the external HUD layout 3, from the variable font (wght 300-800).

  python3 make_static_cuts.py AstaSans-VariableFont_wght.ttf .   (needs fonttools)

raylib cannot pick a variable font's weight, so each weight the screen uses is cut out. Regular and SemiBold keep every
glyph (music titles, artists and sign captions can be Korean); Medium, Bold and SemiBold-Tnum only draw numbers and
units, so they keep Latin. Digits are remapped to their tabular (tnum) forms, except in SemiBold (text), so speeds and
distances do not jitter. Source: https://github.com/42dot/Asta-Sans (OFL 1.1, no Reserved Font Name, see OFL.txt), so
the cuts keep the Asta Sans name.
"""
import sys
from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

src, out = sys.argv[1], sys.argv[2]
LATIN = list(range(0x20, 0x7F)) + [0xA0, 0xB7, 0x2013, 0x2014, 0x2019, 0x201C, 0x201D, 0x2026]


def tnum_map(font):
  gsub = font["GSUB"].table
  lookups = set()
  for rec in gsub.FeatureList.FeatureRecord:
    if rec.FeatureTag == "tnum":
      lookups.update(rec.Feature.LookupListIndex)
  mapping = {}
  for i in lookups:
    for st in gsub.LookupList.Lookup[i].SubTable:
      st = getattr(st, "ExtSubTable", st)
      mapping.update(getattr(st, "mapping", {}) or {})
  return mapping


# (file suffix, weight, keeps every glyph, tabular digits)
CUTS = (("Regular", 400, True, True), ("SemiBold", 600, True, False), ("Medium", 500, False, True),
        ("Bold", 700, False, True), ("SemiBold-Tnum", 600, False, True))
for name, wght, full, tnum in CUTS:
  font = instancer.instantiateVariableFont(TTFont(src), {"wght": wght})
  font.flavor = None
  changed = 0
  if tnum:
    mapping = tnum_map(font)
    for table in font["cmap"].tables:
      for cp in range(0x30, 0x3A):
        glyph = table.cmap.get(cp)
        if glyph in mapping:
          table.cmap[cp] = mapping[glyph]
          changed += 1
  for rec in font["name"].names:
    if rec.nameID in (1, 2, 4, 6, 16, 17):
      rec.string = {1: "Asta Sans", 2: name, 4: f"Asta Sans {name}", 6: f"AstaSans-{name}",
                    16: "Asta Sans", 17: name}[rec.nameID]
  font["OS/2"].usWeightClass = wght
  if not full:
    opts = subset.Options()
    opts.layout_features = ["*"]
    opts.name_IDs = ["*"]
    opts.notdef_outline = True
    sub = subset.Subsetter(opts)
    sub.populate(unicodes=LATIN)
    sub.subset(font)
  font.save(f"{out}/AstaSans-{name}.ttf")
  print(name, wght, "tnum digits", changed, "glyphs", len(font.getGlyphOrder()))
