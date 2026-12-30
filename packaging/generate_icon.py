"""Generate a simple, minimalist flat-vector Gırgır app icon.

Outputs multi-size ``packaging/girgir.ico`` and ``web/favicon.png`` (256x256).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
ICO_PATH = ROOT / "packaging" / "girgir.ico"
ICNS_PATH = ROOT / "packaging" / "girgir.icns"
FAVICON_PATH = ROOT / "web" / "favicon.png"
WEB_ICO_PATH = ROOT / "web" / "favicon.ico"
SIZE = 1024


def _make_dark_blue_bg(size: int) -> Image.Image:
    """Clean, solid deep dark ocean blue rounded-square background."""
    yy = np.linspace(0.0, 1.0, size, dtype=np.float32)[:, None]
    # Very subtle top-to-bottom deep ocean tone (still reads as clean dark blue)
    top = np.array([13.0, 38.0, 74.0], dtype=np.float32)   # #0d264a
    bot = np.array([7.0, 21.0, 44.0], dtype=np.float32)    # #07152c
    rgb = top * (1.0 - yy[:, :, None]) + bot * yy[:, :, None]
    rgb = np.broadcast_to(rgb, (size, size, 3)).astype(np.uint8)

    bg = Image.fromarray(rgb, mode="RGB").convert("RGBA")
    mask = Image.new("L", (size, size), 0)
    dm = ImageDraw.Draw(mask)
    pad = int(size * 0.03)
    rad = int(size * 0.22)
    dm.rounded_rectangle([pad, pad, size - pad, size - pad], radius=rad, fill=255)
    bg.putalpha(mask)
    return bg


def _draw_thick_curve(
    draw: ImageDraw.ImageDraw,
    pts: list[tuple[float, float]],
    width: int,
    color: tuple[int, int, int, int],
) -> None:
    """Draw a smooth anti-aliased polyline with perfectly rounded caps and joins."""
    r = width / 2.0
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        draw.line([x0, y0, x1, y1], fill=color, width=width)
        draw.ellipse([x0 - r, y0 - r, x0 + r, y0 + r], fill=color)
    xn, yn = pts[-1]
    draw.ellipse([xn - r, yn - r, xn + r, yn + r], fill=color)


def _cubic_bezier(p0, p1, p2, p3, n: int = 40) -> list[tuple[float, float]]:
    pts = []
    for i in range(n + 1):
        t = i / float(n)
        u = 1.0 - t
        x = (u**3) * p0[0] + 3 * (u**2) * t * p1[0] + 3 * u * (t**2) * p2[0] + (t**3) * p3[0]
        y = (u**3) * p0[1] + 3 * (u**2) * t * p1[1] + 3 * u * (t**2) * p2[1] + (t**3) * p3[1]
        pts.append((x, y))
    return pts


def generate_icon() -> None:
    # Draw at 2x (2048) then downsample to 1024 for razor-sharp vector anti-aliasing
    S = SIZE * 2
    img = _make_dark_blue_bg(S)
    d = ImageDraw.Draw(img)

    # Palette: simple flat vector (crisp white + bright aqua cyan on dark blue)
    WHITE = (248, 250, 252, 255)
    CYAN = (56, 189, 248, 255)
    SOFT_CYAN = (56, 189, 248, 125)
    NAVY = (9, 28, 56, 255)

    # 1. Clean ground/water sweep line & subtle motion dashes behind the gırgır (left)
    _draw_thick_curve(d, [(250, 1410), (500, 1410)], width=34, color=SOFT_CYAN)
    _draw_thick_curve(d, [(340, 1250), (510, 1250)], width=28, color=SOFT_CYAN)

    # 2. Classic Turkish Gırgır — clean minimalist side-view vector gliding left -> right
    # Ergonomic swept handle rising diagonally up-left from the rear of the body
    handle_pts = _cubic_bezier(
        (780, 1080),  # rear joint
        (610, 860),   # smooth upward curve
        (460, 690),
        (330, 560),   # handle grip end
        n=48,
    )
    _draw_thick_curve(d, handle_pts, width=104, color=WHITE)
    # Minimal cyan grip accent at the top of the handle
    grip_pts = _cubic_bezier((455, 685), (410, 640), (370, 600), (330, 560), n=24)
    _draw_thick_curve(d, grip_pts, width=104, color=CYAN)

    # Sleek angular clamshell sweeper body (low profile, wider at rear, tapered open mouth at front-right)
    body_poly = [
        (610, 1340),  # bottom-left corner
        (610, 1140),  # rear vertical rise
        (730, 1030),  # rounded top-back slope
        (1140, 1060), # sleek sloped hood toward front
        (1340, 1210), # tapered front nozzle/mouth lip
        (1320, 1340), # front-bottom edge
    ]
    d.polygon(body_poly, fill=WHITE)
    # Round the corners smoothly by stroking the body contour with rounded joins
    _draw_thick_curve(d, body_poly + [body_poly[0]], width=96, color=WHITE)

    # Clean diagonal cut-out stripe on the body (classic minimalist sweeper detail)
    _draw_thick_curve(d, [(760, 1155), (1120, 1180)], width=42, color=NAVY)

    # Two iconic Gırgır roller wheels peeking neatly underneath the flat base
    for wx in (790, 1165):
        wy = 1395
        # Dark blue cutout notch separating wheel from body
        d.ellipse([wx - 118, wy - 118, wx + 118, wy + 118], fill=NAVY)
        # Crisp cyan brush roller circle
        d.ellipse([wx - 88, wy - 88, wx + 88, wy + 88], fill=CYAN)
        # Minimal dark center hub
        d.ellipse([wx - 32, wy - 32, wx + 32, wy + 32], fill=NAVY)

    # 3. Clean crisp backscatter dots curving into the front mouth of the Gırgır (right side)
    # Simple flat white circles of varying sizes — unmistakable underwater backscatter!
    dots = [
        # (x, y, radius, color)
        (1475, 1315, 58, WHITE),   # right at the sweeping mouth
        (1585, 1185, 44, WHITE),   # pulled upward into flow
        (1690, 1335, 72, WHITE),   # medium bokeh dot
        (1735, 1065, 34, WHITE),   # smaller floating speck
        (1560, 1020, 26, CYAN),    # faint cyan speck
        (1435, 1125, 28, WHITE),   # close tiny speck
        (1815, 1210, 38, WHITE),   # outer speck
        (1635, 1455, 30, SOFT_CYAN),
        (1820, 1400, 24, WHITE),
        (1685, 920, 22, SOFT_CYAN),
    ]
    for dx, dy, dr, col in dots:
        d.ellipse([dx - dr, dy - dr, dx + dr, dy + dr], fill=col)

    # Downsample cleanly 2x -> 1024x1024
    final_1024 = img.resize((SIZE, SIZE), Image.Resampling.LANCZOS)

    FAVICON_PATH.parent.mkdir(parents=True, exist_ok=True)
    ICO_PATH.parent.mkdir(parents=True, exist_ok=True)

    favicon = final_1024.resize((256, 256), Image.Resampling.LANCZOS)
    favicon.save(FAVICON_PATH, format="PNG", optimize=True)

    ico_sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]
    final_1024.save(ICO_PATH, format="ICO", sizes=ico_sizes)
    final_1024.save(WEB_ICO_PATH, format="ICO", sizes=ico_sizes)
    final_1024.save(ICNS_PATH, format="ICNS")
    print(f"Generated {ICO_PATH} ({ICO_PATH.stat().st_size} bytes), {ICNS_PATH} ({ICNS_PATH.stat().st_size} bytes), {WEB_ICO_PATH}, and {FAVICON_PATH}")


if __name__ == "__main__":
    generate_icon()
