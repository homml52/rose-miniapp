"""Create the reference-guided glyph sprite atlas and animation map.

The single clean source crop is divided into small text-sized tiles. The tiles
are later drawn and animated individually; the original video is never played.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from replace_phrase import main as apply_phrase

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "reference" / "rose_reference.png"
ATLAS_OUT = ROOT / "flower_glyph_atlas.png"
MAP_OUT = ROOT / "flower_glyph_map.json"

STAGE_W, STAGE_H = 512, 620
CELL_W, CELL_H = 7, 11
# Crop only empty top/bottom canvas space; flower coordinates and shape stay unchanged.
MAP_TOP = 65


def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


def main() -> None:
    if not SOURCE.exists():
        raise SystemExit(f"Не найден референс: {SOURCE}")

    source = Image.open(SOURCE).convert("RGB")
    scaled_h = round(source.height * STAGE_W / source.width)
    source = source.resize((STAGE_W, scaled_h), Image.Resampling.LANCZOS)

    # Increase the saturated rose tones while preserving the original highlights.
    vivid = ImageEnhance.Color(source).enhance(2.8)
    vivid = ImageEnhance.Brightness(vivid).enhance(1.45)
    vivid = ImageEnhance.Contrast(vivid).enhance(1.25)
    # Restore edge definition lost in the low-bitrate source without redrawing
    # or changing the petal layout. Sharpen the tiny letter strokes, not the shape.
    vivid = vivid.filter(ImageFilter.UnsharpMask(radius=0.8, percent=230, threshold=2))

    raw = np.asarray(source, dtype=np.float32)
    rgb = np.asarray(vivid, dtype=np.float32)
    gray = raw[..., 0] * 0.2126 + raw[..., 1] * 0.7152 + raw[..., 2] * 0.0722
    height, width = gray.shape

    alpha = np.clip((gray - 1.5) * 3.2, 0, 255).astype(np.uint8)
    # Sharpen the alpha edges too, so neighboring letters do not blend together.
    alpha = np.asarray(Image.fromarray(alpha).filter(
        ImageFilter.UnsharpMask(radius=0.65, percent=170, threshold=2)
    ), dtype=np.uint8)
    rgba = np.dstack((rgb.clip(0, 255).astype(np.uint8), alpha))
    atlas = Image.fromarray(rgba, "RGBA")
    atlas.save(ATLAS_OUT, optimize=True)

    glyphs = []
    for y in range(0, height - CELL_H + 1, CELL_H):
        for x in range(0, width - CELL_W + 1, CELL_W):
            patch = gray[y:y + CELL_H, x:x + CELL_W]
            peak = float(patch.max())
            mean = float(patch.mean())
            if peak < 7.0 or mean < 0.8:
                continue

            dx = x + CELL_W * 0.5 - STAGE_W * 0.5
            dy = y + CELL_H * 0.5 - scaled_h * 0.5
            radius = math.hypot(dx, dy)
            theta = math.atan2(dy, dx)
            layer = 3 if radius < 58 else 2 if radius < 126 else 1 if radius < 194 else 0
            sector = int(((theta + math.pi + 0.15) % (2 * math.pi)) / (2 * math.pi / 5)) % 5
            seed = (x * 73856093 ^ y * 19349663) & 0xFFFFFFFF
            phase = theta * 2.1 + radius * 0.025 + ((seed >> 8) % 1000) / 1000.0 * 0.9
            glyphs.append({
                "x": x,
                "y": MAP_TOP + y,
                "sx": x,
                "sy": y,
                "layer": layer,
                "sector": sector,
                "radius": round(radius, 2),
                "theta": round(theta, 4),
                "phase": round(phase, 4),
            })

    payload = {
        "version": 5,
        "stage": {"width": STAGE_W, "height": STAGE_H, "cellWidth": CELL_W, "cellHeight": CELL_H},
        "atlas": ATLAS_OUT.name,
        "reference": "reference/rose_reference.png",
        "method": "reference-guided sprite atlas; sharpened glyph edges; every cell is drawn and animated individually at runtime",
        "glyphs": glyphs,
    }
    compact = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    MAP_OUT.write_text(compact, encoding="utf-8")
    # The browser version uses the same data through a normal script tag so
    # index.html also works when opened directly with file://.
    (ROOT / "flower_glyph_map.js").write_text(
        "window.FLOWER_GLYPH_MAP = " + compact + ";\n", encoding="utf-8"
    )
    apply_phrase()
    print(f"Создана карта из {len(glyphs)} ячеек; фраза «с+м» применена")


if __name__ == "__main__":
    main()
