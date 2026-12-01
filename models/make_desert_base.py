"""Desert base colour for the Unity worksite: the baked terrain colour times large-scale variation.

The Blender bake gives the desert one flat sand colour (plus contact shading around the pad), which reads
as a flat brown sheet from the overview camera. This adds what the eye expects from a real inland desert at
1.2 m per texel: broad lighter and darker patches (gravel, wind-sorted sand), elongated wind streaks and
dune ridges, and fine mottling. The baked contact shading near the pad is kept because it is multiplied in.

Usage: python models/make_desert_base.py <worksite.glb> <out.jpg>
Deterministic (fixed seed), so the output only changes when this file changes.
"""
import json
import struct
import sys
from io import BytesIO

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter

SIZE = 4096
RNG = np.random.default_rng(6203)


def terrain_base(glb_path: str) -> np.ndarray:
    data = open(glb_path, "rb").read()
    length = struct.unpack("<I", data[12:16])[0]
    gltf = json.loads(data[20:20 + length])
    binary = 20 + length + 8
    for image in gltf["images"]:
        if image.get("name") == "terrain_baseColor":
            view = gltf["bufferViews"][image["bufferView"]]
            start = binary + view.get("byteOffset", 0)
            img = Image.open(BytesIO(data[start:start + view["byteLength"]])).convert("RGB")
            return np.asarray(img.resize((SIZE, SIZE), Image.LANCZOS)).astype(np.float32) / 255.0
    raise SystemExit("terrain_baseColor not found in the GLB")


def noise(cells: int, size: int = SIZE, stretch=(1.0, 1.0)) -> np.ndarray:
    """Smooth value noise, roughly -1..1, tileable, `cells` features across the plane (stretched per axis)."""
    cy, cx = max(2, int(cells * stretch[0])), max(2, int(cells * stretch[1]))
    grid = RNG.standard_normal((cy, cx)).astype(np.float32)
    img = Image.fromarray(grid, mode="F").resize((size, size), Image.BICUBIC)
    # Blur by about a third of a feature so the bicubic grid never shows as square blobs.
    out = gaussian_filter(np.asarray(img), sigma=(size / cy / 3.0, size / cx / 3.0), mode="wrap")
    return out / (np.abs(out).max() + 1e-6)


def main(glb: str, out: str) -> None:
    base = terrain_base(glb)
    y, x = np.mgrid[0:SIZE, 0:SIZE].astype(np.float32) / SIZE

    patches = 0.6 * noise(7) + 0.4 * noise(16)                 # 300-700 m: gravel plains vs. sand sheets
    mid = 0.6 * noise(70) + 0.4 * noise(140)                    # 35-70 m mottling
    fine = noise(900)                                           # ~5 m grain
    # Dune ridges: a warped stripe field across the prevailing wind, with soft crests.
    warp = 0.035 * noise(10) + 0.01 * noise(40)
    phase = (x * 0.94 + y * 0.34 + warp) * 95.0                 # ~50 m spacing
    ridges = (np.sin(phase * 2 * np.pi) * 0.5 + 0.5) ** 3
    ridge_mask = np.clip(noise(12) * 1.4 + 0.2, 0, 1)           # dune fields come and go
    streaks = noise(60, stretch=(0.25, 2.5))                    # wind streaks along x

    light = 1.0 + 0.085 * patches + 0.04 * mid + 0.022 * fine + 0.05 * ridges * ridge_mask + 0.025 * streaks
    # Gravel patches are greyer and a little darker; wind-sorted sand is warmer.
    gravel = np.clip(-patches * 1.6, 0, 1)[..., None]
    tint = (1 - gravel) * np.array([1.02, 1.0, 0.96]) + gravel * np.array([0.93, 0.94, 0.97])

    result = base * light[..., None] * tint
    Image.fromarray((np.clip(result, 0, 1) * 255 + 0.5).astype(np.uint8)).save(out, quality=90, optimize=True)
    print(out, result.mean(axis=(0, 1)), result.std(axis=(0, 1)))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
