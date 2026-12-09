"""Draw a dotted flat world map in the same style as the site's dotted globe.

Land outlines: Natural Earth 1:110m land (public domain), ne_110m_land.geojson.
Usage:  python make_worldmap.py path/to/ne_110m_land.geojson path/to/out.webp
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

W, SS = 1400, 3                 # final width in pixels (shown at about half that), supersampling factor
LAT_TOP, LAT_BOT = 82.0, -57.0  # leaves out Antarctica
STEP = 2.0                      # dot spacing in degrees
LAND, OCEAN = (37, 99, 235), (96, 165, 250)   # the globe's own two blues


def load_polygons(path):
    polys = []
    for feat in json.loads(Path(path).read_text(encoding="utf-8"))["features"]:
        geom = feat["geometry"]
        parts = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
        for rings in parts:
            xs, ys = [p[0] for p in rings[0]], [p[1] for p in rings[0]]
            polys.append((min(xs), max(xs), min(ys), max(ys), rings[0], rings[1:]))
    return polys


def in_ring(ring, x, y):
    hit, j = False, len(ring) - 1
    for i in range(len(ring)):
        xi, yi, xj, yj = ring[i][0], ring[i][1], ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def is_land(polys, lon, lat):
    for x0, x1, y0, y1, outer, holes in polys:
        if x0 <= lon <= x1 and y0 <= lat <= y1 and in_ring(outer, lon, lat):
            return not any(in_ring(h, lon, lat) for h in holes)
    return False


def main(src, out):
    polys = load_polygons(src)
    h = round(W * (LAT_TOP - LAT_BOT) / 360)
    w2, h2 = W * SS, h * SS
    px = w2 / 360.0                                    # pixels per degree at the working size
    img = Image.new("RGBA", (w2, h2), LAND + (0,))
    draw = ImageDraw.Draw(img)
    row, lat = 0, LAT_TOP - STEP / 2
    while lat > LAT_BOT:
        lon = -180 + STEP / 2 + (STEP / 2 if row % 2 else 0)   # alternate rows are offset, as on the globe
        while lon < 180:
            x, y = (lon + 180) * px, (LAT_TOP - lat) * px
            if is_land(polys, lon, lat):
                half = px * STEP * 0.36
                col = LAND + (int(255 * 0.62),)
            else:
                half = px * STEP * 0.13
                col = OCEAN + (int(255 * 0.20),)
            draw.rectangle([x - half, y - half, x + half, y + half], fill=col)
            lon += STEP
        row += 1
        lat -= STEP
    img = img.convert("RGBa").resize((W, h), Image.LANCZOS).convert("RGBA")   # premultiplied: no colour fringes

    # fade towards the left and the bottom so the map melts into the page behind the title
    a = np.asarray(img, np.float32).copy()
    yy, xx = np.mgrid[0:h, 0:W].astype(np.float32)
    fx, fy = xx / (W - 1), yy / (h - 1)
    left = np.clip((fx - 0.04) / 0.42, 0.0, 1.0)
    bottom = np.clip((1.0 - fy) / 0.38, 0.0, 1.0)
    right = np.clip((1.0 - fx) / 0.05, 0.0, 1.0)
    top = np.clip(fy / 0.06, 0.0, 1.0)
    a[..., 3] *= left * bottom * right * top
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), "RGBA").save(out_path, "WEBP", quality=88, alpha_quality=90, method=6)
    print(f"wrote {out_path} {W}x{h} ({out_path.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
