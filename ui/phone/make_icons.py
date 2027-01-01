"""Draw the home-screen icons (the app's pulse-line mark) with the standard library only.

Run from the repo root:  uv run python ui/phone/make_icons.py
"""

import struct
import zlib
from pathlib import Path

# the mark from the desktop sidebar, on its 24x24 grid
POINTS = [(3, 12), (7, 12), (10, 4), (14, 20), (17, 12), (21, 12)]
BG, FG = (17, 19, 22), (124, 151, 255)
HALF_WIDTH = 1.15


def distance(px: float, py: float) -> float:
    best = 1e9
    for (ax, ay), (bx, by) in zip(POINTS, POINTS[1:], strict=False):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5)
    return best


def png(size: int) -> bytes:
    scale = size / 28  # a margin of 2 grid units all round
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        for x in range(size):
            d = distance((x + 0.5) / scale - 2, (y + 0.5) / scale - 2)
            a = max(0.0, min(1.0, (HALF_WIDTH - d) * scale + 0.5))
            rows.extend(round(b + (f - b) * a) for b, f in zip(BG, FG, strict=True))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b"")


if __name__ == "__main__":
    out = Path(__file__).parent / "public"
    for n in (180, 192, 512):
        (out / f"icon-{n}.png").write_bytes(png(n))
        print(f"icon-{n}.png")
