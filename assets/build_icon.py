"""Icône de Pince : le trombone vient d'une génération Higgsfield (gpt_image_2_6). Le fond de l'image est taché
de brun, donc on ne garde que le trait blanc (le canal bleu le sépare de l'ambre) et on le repose sur une tuile
plate dessinée ici."""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
OUT = 2048
AMBER, INK = (242, 84, 45), (245, 241, 234)   # même orangé que Flow Local, trombone « papier »

src = Image.open(HERE / "logo_src.png").convert("RGB")
rgb = np.array(src).astype(float)
blue = rgb[..., 2]
alpha = np.clip((blue - 120) / (235 - 120), 0, 1)          # ambre/brun : bleu < 110 ; blanc : bleu > 235
alpha[: int(src.height * 0.03)] = 0                          # pas de bord
ys, xs = np.where(alpha > 0.15)
glyph = Image.fromarray((alpha[ys.min():ys.max() + 1, xs.min():xs.max() + 1] * 255).astype("uint8"))

tile = Image.new("RGBA", (OUT, OUT), (0, 0, 0, 0))
m = int(OUT * 0.04)
ImageDraw.Draw(tile).rounded_rectangle([m, m, OUT - m, OUT - m], radius=int(OUT * 0.215), fill=AMBER + (255,))

target_h = OUT * 0.60
s = target_h / glyph.height
g = glyph.resize((int(glyph.width * s), int(glyph.height * s)), Image.LANCZOS)
ink = Image.new("RGBA", g.size, INK + (255,))
ink.putalpha(g)
tile.alpha_composite(ink, ((OUT - g.width) // 2, (OUT - g.height) // 2))

final = tile.resize((1024, 1024), Image.LANCZOS)
final.save(HERE / "logo.png")
final.save(HERE / "icon.ico", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)])
print("ok", glyph.size)
