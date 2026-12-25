"""Interactive ASCII rose built from individually animated glyph tiles.

The original video exposes the LAYERS/petal/shade formulas but hides several
helpers. A clean frame is therefore converted into a small glyph-sprite atlas:
each text-sized tile is a separate object. Python draws, moves, blooms and
scatters those tiles at runtime. No video or pre-rendered animation is played.

Run:       py bloom.py
Preview:   py bloom.py --preview flower_preview.png
GIF:       py bloom.py --export-gif flower.gif --fps 8
"""
from __future__ import annotations

import argparse
import json
import math
import random
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Sequence

from PIL import Image
import numpy as np

ROOT = Path(__file__).resolve().parent
MAP_FILE = ROOT / "flower_glyph_map.json"
ATLAS_FILE = ROOT / "flower_glyph_atlas.png"

# Phrase redrawn at high clarity; original flower geometry and animation retained
WORD = "с+м "
LAYERS: list[tuple[int, float]] = [(3, .30), (4, .42), (5, .55), (5, .67)]
LIGHT = (-0.45, -0.70, 0.55)

# Logical geometry remains 512x620; final raster output uses a 2x atlas.
LOGICAL_WIDTH, LOGICAL_HEIGHT = 512, 620
RENDER_SCALE = 2
WIDTH, HEIGHT = LOGICAL_WIDTH * RENDER_SCALE, LOGICAL_HEIGHT * RENDER_SCALE
CENTER_X, CENTER_Y = LOGICAL_WIDTH // 2, 300
CELL_W, CELL_H = 7, 11
DRAW_CELL_W, DRAW_CELL_H = CELL_W * RENDER_SCALE, CELL_H * RENDER_SCALE
BANK_Y = 468 * RENDER_SCALE
ROSE_BANK = (0, 14, 28)
TITLE_BANK = (84, 98, 112)
FPS = 12
BLOOM_DURATION = 4.65
AUTO_DISSOLVE_AT = 11.0
DISSOLVE_DURATION = 8.2
BLACK = (0, 0, 0)


def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


def mix(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def ease(value: float) -> float:
    value = clamp(value)
    return value * value * (3.0 - 2.0 * value)


def dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a: Sequence[float], b: Sequence[float]) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def normalize(v: Sequence[float]) -> tuple[float, float, float]:
    length = math.sqrt(dot(v, v)) or 1.0
    return (v[0] / length, v[1] / length, v[2] / length)


def curl(layer: int, bloom: float) -> float:
    """Reconstructed helper used by the visible petal() equation."""
    return mix(0.12 + layer * 0.035, 0.40 + layer * 0.055, ease(bloom))


def along(distance: float, angle: float) -> tuple[float, float, float]:
    return (distance * math.sin(angle), 0.0, distance * math.cos(angle))


def rotate(phi: float, radial: Sequence[float], side: float) -> tuple[float, float, float]:
    x, y, z = radial
    c, s = math.cos(phi), math.sin(phi)
    rx, rz = x * c - z * s, x * s + z * c
    radius = math.hypot(rx, rz) or 1.0
    return (rx - side * rz / radius, y, rz + side * rx / radius)


def petal_point(layer: int, i: int, u: float, v: float, bloom: float) -> tuple[float, float, float]:
    """Visible source formula plus a reconstructed cupped surface."""
    k, length = LAYERS[layer]
    phi = 2 * math.pi * i / k + layer * 0.07
    tilt = mix(0.06, 0.30 + layer * 0.21, ease(bloom))
    amount = curl(layer, bloom)
    width = length * math.sin(math.pi * u) ** 0.75
    a = tilt + amount * u * u
    point = along(u * length, a)
    x, y0, z = rotate(phi, point, v * width)
    profile = max(0.0, math.sin(math.pi * u))
    cup = length * (0.78 + 0.10 * layer) * v * v * profile
    midrib = length * 0.13 * profile * math.exp(-((v / 0.12) ** 2))
    rolled_lip = length * 0.19 * profile * math.exp(-((abs(v) - 0.40) / 0.075) ** 2)
    edge_drop = length * 0.045 * abs(v) ** 2.2 * profile
    cross_fold = length * 0.045 * v * math.sin(2 * math.pi * u + layer * 0.72) * profile
    return x, y0 - cup + midrib + rolled_lip - edge_drop + cross_fold + layer * 0.045, z


def shade(normal: Sequence[float], light: Sequence[float] = LIGHT) -> float:
    """Lighting expression visible in the reference source."""
    diffuse = max(0.0, dot(normal, light))
    rim = (1 - abs(normal[1])) ** 2 * 0.35
    return 0.10 + 0.78 * diffuse + rim


@dataclass
class GlyphTile:
    x: float
    y: float
    sx: int
    sy: int
    phase: float
    layer: int
    sector: int
    radius: float
    theta: float
    alpha: float = 1.0
    vx: float = 0.0
    vy: float = 0.0
    delay: float = 0.0
    size: float = 1.0
    tx: float | None = None
    ty: float | None = None


class FlowerRenderer:
    def __init__(self, render_scale: int = 2) -> None:
        self.render_scale = 2 if int(render_scale) >= 2 else 1
        factor = RENDER_SCALE // self.render_scale
        self.width = LOGICAL_WIDTH * self.render_scale
        self.height = LOGICAL_HEIGHT * self.render_scale
        self.draw_cell_w = CELL_W * self.render_scale
        self.draw_cell_h = CELL_H * self.render_scale
        if not MAP_FILE.exists() or not ATLAS_FILE.exists():
            raise SystemExit("Нет flower_glyph_map.json или flower_glyph_atlas.png. Запусти build_glyph_map.py.")
        try:
            data = json.loads(MAP_FILE.read_text(encoding="utf-8"))
            atlas_info = data.get("atlasCell", {})
            self.bank_y = int(atlas_info.get("bankY", BANK_Y)) // factor
            self.rose_bank = tuple(int(v) // factor for v in atlas_info.get("rose", ROSE_BANK))
            self.title_bank = tuple(int(v) // factor for v in atlas_info.get("title", TITLE_BANK))
            self.tiles = [GlyphTile(
                x=float(g["x"]), y=float(g["y"]), sx=int(g["sx"]) // factor, sy=int(g["sy"]) // factor,
                phase=float(g["phase"]), layer=int(g["layer"]), sector=int(g["sector"]),
                radius=float(g["radius"]), theta=float(g["theta"]),
            ) for g in data["glyphs"]]
            self.atlas = Image.open(ATLAS_FILE).convert("RGBA")
            if self.render_scale == 1:
                self.atlas = self.atlas.resize((512, 480), Image.Resampling.LANCZOS)
            self.atlas_pixels = np.asarray(self.atlas, dtype=np.uint8)
            if not self.tiles:
                raise ValueError("empty glyph tile map")
            self.pixel_dx, self.pixel_dy = np.meshgrid(
                np.arange(self.draw_cell_w), np.arange(self.draw_cell_h)
            )
            self.pixel_dx = self.pixel_dx.reshape(-1)
            self.pixel_dy = self.pixel_dy.reshape(-1)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError, OSError) as exc:
            raise SystemExit(f"Не удалось загрузить карту цветка: {exc}") from exc

    def pose_flower(self, bloom: float, motion_time: float = 0.0) -> list[GlyphTile]:
        """Original v4 flower geometry; no overlay glyphs are added."""
        b = ease(bloom)
        breathing = 1.0 + 0.015 * math.sin(motion_time * 1.15)
        global_angle = math.radians(1.10 * math.sin(motion_time * 0.39))
        ca, sa = math.cos(global_angle), math.sin(global_angle)
        posed: list[GlyphTile] = []

        for g in self.tiles:
            layer_lag = (3 - g.layer) * 0.035
            layer_open = ease((b - layer_lag) / max(0.001, 1.0 - layer_lag))
            scale = 0.16 + 0.84 * layer_open
            dx = (g.x + CELL_W * 0.5 - CENTER_X) * scale * breathing
            dy = (g.y + CELL_H * 0.5 - CENTER_Y) * scale * breathing
            rx, ry = dx * ca - dy * sa, dx * sa + dy * ca

            sector_phase = motion_time * 0.72 + g.sector * (2 * math.pi / 5) + g.phase * 0.22
            radial_wave = math.sin(sector_phase + g.radius * 0.006)
            tangent_wave = math.cos(sector_phase * 0.83 + g.phase)
            amp = (1.05 + (3 - g.layer) * 0.14) * layer_open
            tx, ty = -math.sin(g.theta), math.cos(g.theta)
            ux, uy = math.cos(g.theta), math.sin(g.theta)
            rx += tx * radial_wave * amp * 1.7 + ux * tangent_wave * amp * 0.75
            ry += ty * radial_wave * amp * 1.7 + uy * tangent_wave * amp * 0.75
            alpha = ease((b - layer_lag * 0.35) / 0.96)
            posed.append(replace(g,
                x=CENTER_X + rx - CELL_W * 0.5,
                y=CENTER_Y + ry - CELL_H * 0.5,
                alpha=alpha,
            ))

        return posed

    def render_tiles(self, items: Sequence[GlyphTile]) -> Image.Image:
        """Fast 2x compositing; source sprites are antialiased at native output size."""
        canvas = np.zeros((self.height * self.width, 3), dtype=np.uint8)
        if not items:
            return Image.fromarray(canvas.reshape(self.height, self.width, 3), mode="RGB")

        gx = np.rint([g.x * self.render_scale for g in items]).astype(np.int32)
        gy = np.rint([g.y * self.render_scale for g in items]).astype(np.int32)
        sx = np.asarray([g.sx for g in items], dtype=np.int32)
        sy = np.asarray([g.sy for g in items], dtype=np.int32)
        ga = np.asarray([clamp(g.alpha) for g in items], dtype=np.float32)
        dx = self.pixel_dx.reshape(1, -1)
        dy = self.pixel_dy.reshape(1, -1)
        dest_x = gx[:, None] + dx
        dest_y = gy[:, None] + dy
        source = self.atlas_pixels[sy[:, None] + dy, sx[:, None] + dx]
        pixel_alpha = source[:, :, 3].astype(np.float32) * ga[:, None]
        values = source[:, :, :3].astype(np.float32) * (pixel_alpha[:, :, None] / 255.0)
        valid = (dest_x >= 0) & (dest_x < self.width) & (dest_y >= 0) & (dest_y < self.height) & (pixel_alpha > 1.0)
        dest_index = (dest_y * self.width + dest_x)[valid]
        colors = values[valid].clip(0, 255).astype(np.uint8)
        canvas[dest_index] = colors
        return Image.fromarray(canvas.reshape(self.height, self.width, 3), mode="RGB")

    def render_flower(self, bloom: float, motion_time: float = 0.0) -> tuple[Image.Image, list[GlyphTile]]:
        items = self.pose_flower(bloom, motion_time)
        return self.render_tiles(items), items

    @staticmethod
    def heart_outline_points(count: int = 104) -> list[tuple[float, float]]:
        """Evenly spaced points on a classic heart curve in logical coordinates."""
        dense = []
        samples = 2400
        for i in range(samples):
            t = 2.0 * math.pi * i / samples
            x = 16.0 * math.sin(t) ** 3
            y = 13.0 * math.cos(t) - 5.0 * math.cos(2*t) - 2.0 * math.cos(3*t) - math.cos(4*t)
            dense.append((x, -y))
        lengths = [0.0]
        for i in range(1, len(dense)):
            lengths.append(lengths[-1] + math.dist(dense[i], dense[i - 1]))
        total = lengths[-1] + math.dist(dense[-1], dense[0])
        result = []
        for k in range(count):
            target = total * k / count
            j = 0
            while j + 1 < len(lengths) and lengths[j + 1] < target:
                j += 1
            frac = (target - lengths[j]) / max(1e-8, lengths[min(j + 1, len(lengths)-1)] - lengths[j])
            x, y = dense[j]
            x2, y2 = dense[min(j + 1, len(dense)-1)]
            px, py = x + (x2-x) * frac, y + (y2-y) * frac
            result.append((CENTER_X + px * 6.0, CENTER_Y + 7.0 + py * 5.7))
        return result

    def make_transition(self, source: Sequence[GlyphTile], seed: int | None = None
                        ) -> tuple[list[GlyphTile], list[GlyphTile]]:
        """Scatter the rose, while a subset of its letters spirals into a heart."""
        rng = random.Random(seed)
        flower_source = [g for g in source if g.layer < 4]
        targets = self.heart_outline_points(104)
        chosen_indices = {round(i * (len(flower_source)-1) / (len(targets)-1)) for i in range(len(targets))}
        ordinary_source = [g for i, g in enumerate(flower_source) if i not in chosen_indices]
        ordinary: list[GlyphTile] = []
        for g in ordinary_source:
            jitter = rng.uniform(-1.0, 1.0)
            angle = g.theta
            speed = rng.uniform(24.0, 42.0)
            ordinary.append(replace(g,
                vx=math.cos(angle) * speed - math.sin(angle) * jitter * 12.0,
                vy=math.sin(angle) * speed + math.cos(angle) * jitter * 10.0,
                delay=rng.uniform(0.0, 0.55),
            ))

        heart: list[GlyphTile] = []
        selected = [flower_source[i] for i in sorted(chosen_indices)]
        for i, (src, (tx, ty)) in enumerate(zip(selected, targets)):
            char_index = i % 3
            heart.append(replace(src,
                sx=self.rose_bank[char_index], sy=self.bank_y,
                alpha=0.0, delay=rng.uniform(0.0, 0.48),
                phase=rng.uniform(0.0, 2 * math.pi),
                tx=tx - CELL_W * 0.5, ty=ty - CELL_H * 0.5,
            ))
        return ordinary, heart

    def render_transition(self, ordinary: Sequence[GlyphTile], heart: Sequence[GlyphTile],
                          elapsed: float) -> Image.Image:
        moved: list[GlyphTile] = []
        for p in ordinary:
            local = elapsed - p.delay
            if local <= 0.0:
                moved.append(p)
                continue
            # Outward drift becomes a broad, smooth orbit and then fades away.
            angle0 = math.atan2(p.vy, p.vx)
            spin = local * 2.25 + p.phase
            radius = 18.0 + 35.0 * local + 3.2 * local * local
            x = p.x + math.cos(angle0 + spin) * radius
            y = p.y + math.sin(angle0 + spin) * radius * 0.78
            y -= 4.0 * math.sin(spin * 0.65)
            alpha = 1.0 - ease((elapsed - 2.7) / 2.7)
            if alpha > 0.012:
                moved.append(replace(p, x=x, y=y, alpha=alpha, size=1.0))

        for h in heart:
            assert h.tx is not None and h.ty is not None
            progress = ease((elapsed - h.delay) / 5.4)
            swirl = (1.0 - progress) * 34.0
            angle = h.phase + elapsed * 3.1
            x = h.x + (h.tx - h.x) * progress + math.cos(angle) * swirl
            y = h.y + (h.ty - h.y) * progress + math.sin(angle) * swirl * 0.72
            alpha = ease((elapsed - 0.35) / 1.35)
            moved.append(replace(h, x=x, y=y, alpha=alpha))

        image = self.render_tiles(moved)
        if elapsed >= 4.6:
            image = self.draw_heart_title(image, ease((elapsed - 4.6) / 1.2))
        return image

    def draw_heart_title(self, image: Image.Image, alpha: float = 1.0) -> Image.Image:
        if alpha <= 0.001:
            return image
        from PIL import ImageDraw, ImageFont, ImageFilter
        try:
            font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
            if not Path(font_path).exists():
                font_path = "C:/Windows/Fonts/consolab.ttf"
            font = ImageFont.truetype(font_path, 58 * self.render_scale // 2)
        except OSError:
            font = ImageFont.load_default()
        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(overlay)
        text = "С+М"
        bbox = d.textbbox((0, 0), text, font=font, stroke_width=2)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        x = (self.width - tw) // 2 - bbox[0]
        y = int(CENTER_Y * self.render_scale + 7 * self.render_scale - th / 2) - bbox[1]
        d.text((x, y), text, font=font, fill=(255, 238, 195, int(255 * alpha)),
               stroke_width=2, stroke_fill=(232, 105, 179, int(230 * alpha)))
        # A restrained glow, kept separate from the sharp text edge.
        glow = overlay.filter(ImageFilter.GaussianBlur(7))
        glow.putalpha(glow.getchannel("A").point(lambda v: int(v * 0.28)))
        base = image.convert("RGBA")
        base.alpha_composite(glow)
        base.alpha_composite(overlay)
        return base.convert("RGB")

    def render_heart_final(self, heart: Sequence[GlyphTile]) -> Image.Image:
        final = [replace(h, x=float(h.tx), y=float(h.ty), alpha=1.0)
                 for h in heart if h.tx is not None and h.ty is not None]
        return self.draw_heart_title(self.render_tiles(final), 1.0)

    def timeline_frame(self, t: float,
                       transition: tuple[Sequence[GlyphTile], Sequence[GlyphTile]] | None = None) -> Image.Image:
        if t < 0.18:
            return Image.new("RGB", (self.width, self.height), BLACK)
        if t < AUTO_DISSOLVE_AT:
            bloom = ease((t - 0.18) / BLOOM_DURATION)
            return self.render_flower(bloom, t)[0]
        if transition is None:
            transition = self.make_transition(self.pose_flower(1.0, AUTO_DISSOLVE_AT), seed=43)
        elapsed = t - AUTO_DISSOLVE_AT
        if elapsed >= DISSOLVE_DURATION:
            return self.render_heart_final(transition[1])
        return self.render_transition(transition[0], transition[1], elapsed)

def create_preview(output: Path, t: float = 8.0) -> None:
    renderer = FlowerRenderer()
    bloom = ease((t - 0.18) / BLOOM_DURATION)
    image, _ = renderer.render_flower(bloom, t)
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output)


def create_transition_preview(output: Path) -> None:
    renderer = FlowerRenderer()
    source = renderer.pose_flower(1.0, AUTO_DISSOLVE_AT)
    transition = renderer.make_transition(source, seed=43)
    renderer.render_heart_final(transition[1]).save(output)


def create_gif(output: Path, fps: int = 8, duration: float = 22.0) -> None:
    # GIF is delivered at 1x (512x620); interactive and still previews use 2x.
    renderer = FlowerRenderer(render_scale=1)
    fps = max(6, min(18, int(fps)))
    count = max(1, int(duration * fps))
    transition = renderer.make_transition(renderer.pose_flower(1.0, AUTO_DISSOLVE_AT), seed=43)
    frames: list[Image.Image] = []
    for index in range(count):
        t = index / fps
        frame = renderer.timeline_frame(t, transition)
        frames.append(frame.convert("P", palette=Image.Palette.ADAPTIVE, colors=256))
    output.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(output, save_all=True, append_images=frames[1:], duration=round(1000 / fps),
                   loop=0, optimize=True, disposal=2)


class FlowerWindow:
    def __init__(self) -> None:
        try:
            import tkinter as tk
            from PIL import ImageTk
        except ImportError as exc:
            raise SystemExit("Для интерактивного окна нужен Tkinter. Обычно он входит в Python для Windows.") from exc

        self.tk = tk
        self.ImageTk = ImageTk
        self.renderer = FlowerRenderer()
        self.root = tk.Tk()
        self.root.title("С+М — ASCII Rose")
        self.root.configure(bg="#000000")
        self.root.resizable(False, False)
        self.canvas = tk.Canvas(self.root, width=LOGICAL_WIDTH, height=LOGICAL_HEIGHT,
                                bg="#000000", highlightthickness=0, bd=0)
        self.canvas.pack()
        self.item = self.canvas.create_image(0, 0, anchor="nw")
        self.photo = None

        self.state = "blooming"
        self.state_started = time.perf_counter()
        self.last_tick = self.state_started
        self.global_time = 0.0
        self.scatter_elapsed = 0.0
        self.ordinary_particles: list[GlyphTile] = []
        self.heart_particles: list[GlyphTile] = []
        self.last_glyphs: list[GlyphTile] = []

        self.canvas.bind("<Button-1>", self.on_click)
        self.root.bind("<space>", self.on_click)
        self.root.bind("r", self.on_reset)
        self.root.bind("R", self.on_reset)
        self.root.bind("<Escape>", lambda _e: self.root.destroy())
        self.tick()

    def start_bloom(self) -> None:
        self.state = "blooming"
        self.state_started = time.perf_counter()
        self.scatter_elapsed = 0.0
        self.ordinary_particles = []
        self.heart_particles = []

    def start_scatter(self) -> None:
        if self.state == "scattering":
            return
        source = self.last_glyphs or self.renderer.pose_flower(1.0, self.global_time)
        self.ordinary_particles, self.heart_particles = self.renderer.make_transition(source)
        self.scatter_elapsed = 0.0
        self.state = "scattering"

    def on_click(self, _event=None) -> None:
        if self.state in ("blooming", "flower"):
            self.start_scatter()
        else:
            self.start_bloom()

    def on_reset(self, _event=None) -> None:
        self.start_bloom()

    def tick(self) -> None:
        now = time.perf_counter()
        dt = min(0.06, max(0.0, now - self.last_tick))
        self.last_tick = now
        self.global_time += dt

        if self.state == "blooming":
            age = now - self.state_started
            bloom = ease((age - 0.18) / BLOOM_DURATION)
            image, self.last_glyphs = self.renderer.render_flower(bloom, self.global_time)
            if age >= 4.85:
                self.state = "flower"
        elif self.state == "flower":
            image, self.last_glyphs = self.renderer.render_flower(1.0, self.global_time)
        elif self.state == "scattering":
            self.scatter_elapsed += dt
            image = self.renderer.render_transition(self.ordinary_particles, self.heart_particles,
                                                    self.scatter_elapsed)
            if self.scatter_elapsed >= DISSOLVE_DURATION:
                self.state = "heart"
                image = self.renderer.render_heart_final(self.heart_particles)
        else:
            image = self.renderer.render_heart_final(self.heart_particles)

        # The renderer is 2x; the desktop preview is scaled down with Lanczos.
        display = image.resize((LOGICAL_WIDTH, LOGICAL_HEIGHT), Image.Resampling.LANCZOS)
        self.photo = self.ImageTk.PhotoImage(display)
        self.canvas.itemconfigure(self.item, image=self.photo)
        self.root.after(25, self.tick)

    def run(self) -> None:
        self.root.mainloop()

def main() -> None:
    parser = argparse.ArgumentParser(description="Interactive ASCII rose")
    parser.add_argument("--preview", type=Path, help="Сохранить PNG предпросмотра")
    parser.add_argument("--export-gif", type=Path, help="Экспортировать процедурную GIF-анимацию")
    parser.add_argument("--fps", type=int, default=8, help="Частота GIF: 6–18 кадров/с")
    parser.add_argument("--duration", type=float, default=22.0, help="Длительность GIF в секундах")
    parser.add_argument("--heart-preview", type=Path, help="Сохранить финальный кадр с сердцем")
    args = parser.parse_args()

    if args.heart_preview:
        create_transition_preview(args.heart_preview)
        print(f"Кадр сердца сохранён: {args.heart_preview}")
    elif args.preview:
        create_preview(args.preview)
        print(f"Предпросмотр сохранён: {args.preview}")
    elif args.export_gif:
        create_gif(args.export_gif, args.fps, args.duration)
        print(f"GIF сохранён: {args.export_gif}")
    else:
        FlowerWindow().run()


if __name__ == "__main__":
    main()
