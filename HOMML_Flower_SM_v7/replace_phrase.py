"""Rebuild the 2x phrase atlas while preserving the original v4 flower silhouette.

Only glyph pixels are redrawn. The map's 2163 x/y coordinates, layer data,
flower motion, and end-heart transition remain unchanged.
"""
from __future__ import annotations
import json
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
MAP = ROOT / "flower_glyph_map.json"
ATLAS = ROOT / "flower_glyph_atlas.png"
SOURCE = ROOT / "flower_glyph_source_atlas.png"
PHRASE = "с+м "
CELL_W, CELL_H, SCALE = 7, 11, 2
BANK_Y = 468 * SCALE
FONT_CANDIDATES = [Path("C:/Windows/Fonts/consolab.ttf"), Path("C:/Windows/Fonts/arialbd.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"), Path("/usr/share/fonts/truetype/liberation2/LiberationMono-Bold.ttf")]

def main() -> None:
    data = json.loads(MAP.read_text(encoding="utf-8"))
    src = np.asarray(Image.open(SOURCE).convert("RGBA"), dtype=np.uint8)
    font_path = next((p for p in FONT_CANDIDATES if p.exists()), None)
    if font_path is None:
        raise SystemExit("Не найден жирный моноширинный шрифт с поддержкой кириллицы.")
    font = ImageFont.truetype(str(font_path), 80)
    out = Image.new("RGBA", (512*SCALE, 468*SCALE+24), (0,0,0,0))
    def mask_for(char: str) -> Image.Image:
        hi = Image.new("L", (CELL_W*8, CELL_H*8), 0)
        d = ImageDraw.Draw(hi); box = d.textbbox((0,0), char, font=font)
        x = (hi.width-(box[2]-box[0]))//2-box[0]; y = (hi.height-(box[3]-box[1]))//2-box[1]
        d.text((x,y), char, font=font, fill=255, stroke_width=1, stroke_fill=255)
        return hi.resize((CELL_W*SCALE,CELL_H*SCALE), Image.Resampling.LANCZOS)
    for g in data["glyphs"]:
        default_sx = int(g["sx"]) if int(data.get("atlasScale", 1)) == 1 else int(g["sx"]) // SCALE
        default_sy = int(g["sy"]) if int(data.get("atlasScale", 1)) == 1 else int(g["sy"]) // SCALE
        sx = int(g.get("sourceSx", default_sx)); sy = int(g.get("sourceSy", default_sy))
        cell = src[sy:sy+CELL_H, sx:sx+CELL_W]
        if cell.shape[:2] != (CELL_H,CELL_W): continue
        alpha0 = cell[...,3].astype(np.float32); coverage = float(alpha0.mean()/255.0)
        ch = PHRASE[(int(g["x"])//CELL_W) % len(PHRASE)]
        g["sx"],g["sy"] = sx*SCALE,sy*SCALE
        if ch == " " or coverage < 0.17: continue
        weights = alpha0 / max(1.0,float(alpha0.sum()))
        base = (cell[...,:3]*weights[...,None]).sum(axis=(0,1))
        if float(base.max()) < 175: base *= 205.0/max(float(base.max()),1.0)
        m = mask_for(ch); a = np.asarray(m,dtype=np.float32)
        old_w = 0.52 + 0.48*np.asarray(Image.fromarray(alpha0.astype(np.uint8),"L").resize(m.size,Image.Resampling.BICUBIC),dtype=np.float32)/255.0
        a = np.clip(a*old_w*min(1.0,coverage/0.48),0,255).astype(np.uint8)
        tile = Image.new("RGBA",m.size,tuple(int(v) for v in np.clip(base,0,255))+(0,)); tile.putalpha(Image.fromarray(a,"L")); out.alpha_composite(tile,(g["sx"],g["sy"]))
    for i,(ch,color) in enumerate((("с",(255,105,194,255)),("+",(255,225,244,255)),("м",(236,76,169,255)))):
        m=mask_for(ch); tile=Image.new("RGBA",m.size,color); tile.putalpha(m); out.alpha_composite(tile,(i*CELL_W*SCALE,BANK_Y))
    out.save(ATLAS,optimize=True)
    data["phrase"]="с+м"; data["atlasScale"]=2
    data["atlasCell"]={"width":14,"height":22,"bankY":BANK_Y,"rose":[0,14,28],"title":[84,98,112]}
    data["method"]="v4 sparse glyph opacity and unchanged coordinates; 2x antialiased atlas with v4-sized, slightly bolder glyphs; no pollen overlay; spiral-heart transition"
    MAP.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
    (ROOT/"flower_glyph_map.js").write_text("window.FLOWER_GLYPH_MAP = "+json.dumps(data,ensure_ascii=False,separators=(",",":"))+";\n",encoding="utf-8")
    print(f"Готово: исходная форма сохранена; {len(data['glyphs'])} координат не менялись.")

if __name__ == "__main__": main()
