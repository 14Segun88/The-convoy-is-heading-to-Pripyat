"""Generate gritty 1K procedural PBR textures for Ruined Pripyat (Soviet panels, cracked roads, rubble, roofs)."""

from __future__ import annotations

from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter


OUT_TEX_DIR = Path(__file__).resolve().parent / "textures"


def _fbm_noise(h: int, w: int, seed: int, octaves: tuple[int, ...] = (8, 24, 64, 160)) -> np.ndarray:
    """Fast multi-octave value noise in [0, 1] using bilinear upsampling."""
    rng = np.random.default_rng(seed)
    acc = np.zeros((h, w), dtype=np.float32)
    weight = 1.0
    w_sum = 0.0
    for grid in octaves:
        gh = max(2, min(h, int(grid)))
        gw = max(2, min(w, int(grid)))
        low = rng.random((gh, gw), dtype=np.float32)
        im = Image.fromarray((low * 255.0).astype(np.uint8), mode="L").resize((w, h), Image.Resampling.BILINEAR)
        acc += (np.asarray(im, dtype=np.float32) / 255.0) * weight
        w_sum += weight
        weight *= 0.52
    return acc / max(1e-6, w_sum)


def build_soviet_panel_facade(variant: int = 0) -> tuple[Path, Path]:
    """Generate 1024x1024 weathered Soviet khrushchevka/panelka facade (albedo + roughness).

    Tile spans 4 floors vertically (12m) and 4 panel bays horizontally (12m), so UV scale = 1/12 m^-1!
    """
    size = 1024
    rng = np.random.default_rng(100 + variant * 37)
    noise_big = _fbm_noise(size, size, seed=200 + variant, octaves=(6, 18, 52, 180))
    noise_fine = _fbm_noise(size, size, seed=300 + variant, octaves=(32, 96, 256))

    # Base concrete color palettes typical of Pripyat (weathered pale gray, dirty ochre-beige, mossy bluish-gray)
    palettes = [
        np.array([138.0, 136.0, 128.0], dtype=np.float32),
        np.array([150.0, 141.0, 124.0], dtype=np.float32),
        np.array([118.0, 125.0, 122.0], dtype=np.float32),
    ]
    base_rgb = palettes[variant % len(palettes)]
    img = np.zeros((size, size, 3), dtype=np.float32)
    for c in range(3):
        img[:, :, c] = base_rgb[c] * (0.72 + 0.42 * noise_big) + (noise_fine - 0.5) * 26.0

    # Vertical rain/moss grime streaks dripping down concrete panels
    streak_col = _fbm_noise(16, size, seed=400 + variant, octaves=(8, 40, 160))
    streak = np.asarray(
        Image.fromarray((streak_col * 255).astype(np.uint8)).resize((size, size), Image.Resampling.BILINEAR),
        dtype=np.float32,
    ) / 255.0
    moss_mask = np.clip((streak - 0.56) * 2.4, 0.0, 0.55)
    img[:, :, 0] *= (1.0 - 0.35 * moss_mask)
    img[:, :, 1] *= (1.0 - 0.16 * moss_mask)
    img[:, :, 2] *= (1.0 - 0.38 * moss_mask)

    rough = np.full((size, size), 218.0, dtype=np.float32) - 25.0 * noise_fine

    pil = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(pil)
    r_pil = Image.fromarray(np.clip(rough, 0, 255).astype(np.uint8), mode="L")
    r_draw = ImageDraw.Draw(r_pil)

    floors = 4
    bays = 4
    fh = size // floors
    bw = size // bays

    # Concrete panel grid seams (classic Soviet prefab joints!)
    for f in range(floors):
        y = f * fh
        draw.rectangle([0, y, size, y + 6], fill=(54, 53, 50))
        draw.rectangle([0, y + 6, size, y + 9], fill=(168, 165, 158))
        r_draw.rectangle([0, y, size, y + 7], fill=245)
    for b in range(bays):
        x = b * bw
        draw.rectangle([x, 0, x + 5, size], fill=(58, 57, 54))
        r_draw.rectangle([x, 0, x + 5, size], fill=245)

    # Shattered / dark abandoned windows + burnt soot plumes + rusted balcony rails
    for f in range(floors):
        for b in range(bays):
            x0 = b * bw + 44
            x1 = (b + 1) * bw - 44
            y0 = f * fh + 42
            y1 = (f + 1) * fh - 52

            # Occasional concrete spall / exposed brick damage around window
            if rng.random() < 0.38:
                sx = int(x0 + rng.integers(-24, 30))
                sy = int(y1 + rng.integers(-6, 18))
                draw.polygon(
                    [(sx, sy), (sx + 48, sy + 4), (sx + 36, sy + 28), (sx + 6, sy + 22)],
                    fill=(102, 68, 54),
                )

            # Soft smoky soot plume rising above fire-damaged windows (~28% of windows)
            burned = rng.random() < 0.28
            if burned:
                soot_mask = Image.new("L", (size, size), 0)
                sd = ImageDraw.Draw(soot_mask)
                sd.polygon(
                    [
                        (x0 + 8, y0 + 10),
                        (x1 - 8, y0 + 10),
                        (x1 + 14, max(0, y0 - 52)),
                        ((x0 + x1) // 2, max(0, y0 - 68)),
                        (x0 - 14, max(0, y0 - 52)),
                    ],
                    fill=185,
                )
                soot_mask = soot_mask.filter(ImageFilter.GaussianBlur(radius=14))
                s_arr = (np.asarray(soot_mask, dtype=np.float32) / 255.0) * (0.55 + 0.45 * noise_fine)
                p_arr = np.asarray(pil, dtype=np.float32)
                for c in range(3):
                    p_arr[:, :, c] = p_arr[:, :, c] * (1.0 - 0.80 * s_arr) + 20.0 * (0.80 * s_arr)
                pil = Image.fromarray(np.clip(p_arr, 0, 255).astype(np.uint8), mode="RGB")
                draw = ImageDraw.Draw(pil)

            # Recessed concrete window sill & lintel
            draw.rectangle([x0 - 8, y0 - 10, x1 + 8, y0], fill=(78, 76, 72))
            draw.rectangle([x0 - 10, y1, x1 + 10, y1 + 12], fill=(162, 159, 152))
            draw.rectangle([x0 - 10, y1 + 12, x1 + 10, y1 + 18], fill=(64, 62, 58))

            # Dark interior void
            void_col = (14, 16, 18) if burned else (22, 26, 29)
            draw.rectangle([x0, y0, x1, y1], fill=void_col)
            r_draw.rectangle([x0, y0, x1, y1], fill=90)

            # Broken wooden/metal frame mullions
            frame_col = (74, 68, 60) if rng.random() < 0.6 else (58, 72, 74)
            draw.rectangle([x0, y0, x1, y1], outline=frame_col, width=5)
            mx = (x0 + x1) // 2
            my = y0 + int((y1 - y0) * 0.34)
            draw.line([(mx, y0), (mx, y1)], fill=frame_col, width=4)
            draw.line([(x0, my), (x1, my)], fill=frame_col, width=3)

            # Intact dusty glass reflections on ~35% of panes; shattered jagged glass on rest
            if not burned and rng.random() < 0.35:
                draw.rectangle([x0 + 6, y0 + 6, mx - 4, my - 4], fill=(48, 62, 68))
                r_draw.rectangle([x0 + 6, y0 + 6, mx - 4, my - 4], fill=45)
            else:
                # Jagged glass shard triangles in corners
                draw.polygon([(x0 + 5, y0 + 5), (x0 + 34, y0 + 5), (x0 + 5, y0 + 28)], fill=(66, 78, 82))
                draw.polygon([(x1 - 5, y1 - 5), (x1 - 28, y1 - 5), (x1 - 5, y1 - 36)], fill=(58, 70, 74))

            # Soviet weathered balcony bar on alternating bays (variant 0/1)
            if (b + variant) % 2 == 0 and f < floors:
                by0 = y1 - 38
                by1 = (f + 1) * fh - 8
                bal_col = (94, 92, 86) if variant != 1 else (106, 98, 86)
                draw.rectangle([x0 - 24, by0, x1 + 24, by1], fill=bal_col, outline=(48, 46, 44), width=3)
                # Rust stains dripping under balcony
                draw.rectangle([x0 - 18, by0 + 4, x1 + 18, by0 + 10], fill=(92, 54, 38))
                r_draw.rectangle([x0 - 24, by0, x1 + 24, by1], fill=230)

    # Cracks across facade
    for _ in range(12):
        cx = int(rng.integers(0, size))
        cy = int(rng.integers(0, size))
        pts = [(cx, cy)]
        for _seg in range(6):
            cx += int(rng.integers(-35, 36))
            cy += int(rng.integers(10, 48))
            pts.append((cx, cy))
        draw.line(pts, fill=(38, 36, 34), width=2)

    pil = pil.filter(ImageFilter.GaussianBlur(radius=0.35))
    albedo_path = OUT_TEX_DIR / f"soviet_panel_{variant}_albedo.png"
    rough_path = OUT_TEX_DIR / f"soviet_panel_{variant}_rough.png"
    pil.save(albedo_path)
    r_pil.save(rough_path)
    return albedo_path, rough_path


def build_ruined_ground_texture() -> Path:
    """1024x1024 overgrown Pripyat earth, dry autumn grass, moss & broken concrete dust."""
    size = 1024
    n1 = _fbm_noise(size, size, seed=501, octaves=(6, 20, 64, 180))
    n2 = _fbm_noise(size, size, seed=502, octaves=(12, 40, 128, 300))

    # Blend dry olive-brown grass, dark damp earth, and faded concrete dirt patches
    grass = np.array([76.0, 86.0, 52.0], dtype=np.float32)
    dirt = np.array([84.0, 74.0, 58.0], dtype=np.float32)
    moss = np.array([56.0, 68.0, 42.0], dtype=np.float32)

    img = np.zeros((size, size, 3), dtype=np.float32)
    t1 = np.clip((n1 - 0.30) * 2.2, 0.0, 1.0)
    t2 = np.clip((n2 - 0.45) * 2.4, 0.0, 1.0)
    for c in range(3):
        mix = grass[c] * t1 + dirt[c] * (1.0 - t1)
        img[:, :, c] = mix * (1.0 - 0.55 * t2) + moss[c] * (0.55 * t2) + (n2 - 0.5) * 20.0

    path = OUT_TEX_DIR / "pripyat_ground_albedo.png"
    Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), mode="RGB").save(path)
    return path


def build_cracked_road_texture() -> Path:
    """512x512 cracked Soviet asphalt with weeds & faded road stripes."""
    size = 512
    rng = np.random.default_rng(612)
    n1 = _fbm_noise(size, size, seed=613, octaves=(8, 32, 128))
    n2 = _fbm_noise(size, size, seed=614, octaves=(16, 64, 256))

    img = np.zeros((size, size, 3), dtype=np.float32)
    for c, base in enumerate((62.0, 63.0, 61.0)):
        img[:, :, c] = base * (0.72 + 0.45 * n1) + (n2 - 0.5) * 22.0

    # Moss / weeds creeping in from road edges
    x_norm = np.abs(np.linspace(-1.0, 1.0, size, dtype=np.float32))[None, :]
    edge_weed = np.clip((x_norm - 0.68) * 3.2 * n2, 0.0, 0.85)
    img[:, :, 0] = img[:, :, 0] * (1.0 - edge_weed) + 64.0 * edge_weed
    img[:, :, 1] = img[:, :, 1] * (1.0 - edge_weed) + 78.0 * edge_weed
    img[:, :, 2] = img[:, :, 2] * (1.0 - edge_weed) + 44.0 * edge_weed

    pil = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(pil)

    # Faded dashed center line
    for y in range(20, size, 96):
        draw.rectangle([size // 2 - 5, y, size // 2 + 5, y + 48], fill=(142, 138, 124))

    # Jagged asphalt cracks
    for _ in range(24):
        cx = int(rng.integers(20, size - 20))
        cy = int(rng.integers(0, size))
        pts = [(cx, cy)]
        for _s in range(6):
            cx += int(rng.integers(-22, 23))
            cy += int(rng.integers(8, 34))
            pts.append((cx, cy))
        draw.line(pts, fill=(28, 30, 26), width=2)

    path = OUT_TEX_DIR / "pripyat_road_albedo.png"
    pil.save(path)
    return path


def build_roof_and_rubble_textures() -> tuple[Path, Path]:
    """512x512 weathered tar roof + concrete rubble/debris textures."""
    size = 512
    n_roof = _fbm_noise(size, size, seed=701, octaves=(6, 24, 96, 256))
    roof = np.zeros((size, size, 3), dtype=np.float32)
    for c, base in enumerate((56.0, 55.0, 52.0)):
        roof[:, :, c] = base * (0.65 + 0.65 * n_roof)
    roof_path = OUT_TEX_DIR / "pripyat_roof_albedo.png"
    Image.fromarray(np.clip(roof, 0, 255).astype(np.uint8), mode="RGB").save(roof_path)

    n_rub = _fbm_noise(size, size, seed=801, octaves=(12, 40, 128, 256))
    rub = np.zeros((size, size, 3), dtype=np.float32)
    for c, base in enumerate((114.0, 106.0, 96.0)):
        rub[:, :, c] = base * (0.55 + 0.85 * n_rub)
    rub_pil = Image.fromarray(np.clip(rub, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(rub_pil)
    rng = np.random.default_rng(802)
    for _ in range(180):
        x = int(rng.integers(0, size))
        y = int(rng.integers(0, size))
        w = int(rng.integers(8, 34))
        h = int(rng.integers(6, 26))
        col = (
            (118, 82, 66)
            if rng.random() < 0.22
            else (int(rng.integers(62, 148)),) * 3
        )
        draw.rectangle([x, y, x + w, y + h], fill=col, outline=(40, 38, 36))
    rub_path = OUT_TEX_DIR / "pripyat_rubble_albedo.png"
    rub_pil.save(rub_path)
    return roof_path, rub_path


def generate_all_textures() -> dict[str, str]:
    OUT_TEX_DIR.mkdir(parents=True, exist_ok=True)
    res: dict[str, str] = {}
    for v in range(3):
        alb, rgh = build_soviet_panel_facade(v)
        res[f"panel_{v}_albedo"] = str(alb)
        res[f"panel_{v}_rough"] = str(rgh)
    res["ground"] = str(build_ruined_ground_texture())
    res["road"] = str(build_cracked_road_texture())
    roof_p, rub_p = build_roof_and_rubble_textures()
    res["roof"] = str(roof_p)
    res["rubble"] = str(rub_p)
    print(f"[TEX] Generated {len(res)} ruined Pripyat PBR textures in {OUT_TEX_DIR}", flush=True)
    return res


if __name__ == "__main__":
    generate_all_textures()
