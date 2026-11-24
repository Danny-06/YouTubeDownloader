"""Draws icon.ico (and icon.png for preview). Needs Pillow: only for regenerating, not for the app."""
import io
import os
import struct

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
S = 1024  # draw large, scale down for each icon size


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def draw():
    top, bottom = (0x7c, 0x86, 0xff), (0x3f, 0x48, 0xc8)
    grad = Image.new("RGB", (S, S))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        gd.line([(0, y), (S, y)], fill=lerp(top, bottom, y / (S - 1)))

    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([40, 40, S - 40, S - 40], radius=220, fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)

    d = ImageDraw.Draw(img)
    white = (255, 255, 255, 255)
    # Play triangle (video), with rounded corners from a thick outline.
    tri = [(392, 230), (392, 610), (712, 420)]
    d.polygon(tri, fill=white)
    d.line(tri + [tri[0]], fill=white, width=60, joint="curve")
    for x, y in tri:
        d.ellipse([x - 30, y - 30, x + 30, y + 30], fill=white)
    # Download tray under it.
    w = 70
    d.rounded_rectangle([250, 770, 774, 770 + w], radius=w // 2, fill=white)
    d.rounded_rectangle([250, 660, 250 + w, 770 + w], radius=w // 2, fill=white)
    d.rounded_rectangle([774 - w, 660, 774, 770 + w], radius=w // 2, fill=white)
    return img


def bmp_frame(img):
    """Classic 32-bit BMP icon frame: what Explorer's small icons expect (PNG only for 256 px)."""
    n = img.width
    header = struct.pack("<IiiHHIIiiII", 40, n, n * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    pixels = img.transpose(Image.FLIP_TOP_BOTTOM).tobytes("raw", "BGRA")
    mask_row = ((n + 31) // 32) * 4
    return header + pixels + b"\x00" * (mask_row * n)  # alpha does the masking


def write_ico(path, frames):
    blobs = []
    for img in frames:
        if img.width >= 256:
            buf = io.BytesIO()
            img.save(buf, "PNG")
            blobs.append(buf.getvalue())
        else:
            blobs.append(bmp_frame(img))
    out = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    for img, blob in zip(frames, blobs):
        dim = 0 if img.width >= 256 else img.width
        out += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
    with open(path, "wb") as f:
        f.write(out + b"".join(blobs))


def main():
    big = draw()
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    frames = [big.resize((n, n), Image.LANCZOS).convert("RGBA") for n in sizes]
    write_ico(os.path.join(HERE, "icon.ico"), frames)
    frames[-1].save(os.path.join(HERE, "icon.png"))
    print("wrote icon.ico")


if __name__ == "__main__":
    main()
