"""gen_icon.py — generate icon.ico for the launcher (stdlib only).

A droplet ring in Nukiroku blue on a transparent ground, drawn as
a 256x256 PNG and wrapped in an ICO container — the same
self-rolled approach PLAY LOG uses for its icon.
"""
import struct
import zlib


def _png(width, height, rgba):
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b""
    for y in range(height):
        raw += b"\0" + rgba[y * width * 4:(y + 1) * width * 4]
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def droplet_icon_png(size=256):
    px = bytearray(size * size * 4)
    cx = size / 2
    # A ring shaped like a droplet: circle bottom, tapered top.
    for y in range(size):
        for x in range(size):
            dx = (x - cx) / (size * 0.36)
            dy = (y - size * 0.58) / (size * 0.36)
            r = (dx * dx + dy * dy) ** 0.5
            taper = 1.0 - max(0.0, (size * 0.58 - y)) / size * 0.9
            rr = r / max(taper, 0.25)
            if 0.72 < rr < 0.98:
                i = (y * size + x) * 4
                px[i:i + 4] = bytes((64, 156, 255, 255))
    return _png(size, size, bytes(px))


def main():
    png = droplet_icon_png()
    ico = struct.pack("<HHH", 0, 1, 1)
    ico += struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), len(ico) + 16)
    ico += png
    with open("icon.ico", "wb") as fh:
        fh.write(ico)
    print("icon.ico written", len(ico), "bytes")


if __name__ == "__main__":
    main()
