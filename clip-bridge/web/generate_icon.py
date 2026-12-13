"""ClipBridgeの仮アイコンを生成する。

実行すると、同じフォルダに次のPNGを上書きする。
- icon.png （512、通常アイコン）
- icon-192.png
- icon-maskable.png （Androidのマスク用。絵柄を中央に寄せている）
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path


BG = (15, 110, 86, 255)
PAPER = (255, 253, 248, 255)
DARK = (8, 61, 48, 255)
LINE = (15, 110, 86, 255)


def clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


class Canvas:
    def __init__(self, size: int, color: tuple[int, int, int, int]) -> None:
        self.size = size
        self.pixels = bytearray(color) * (size * size)

    def set_pixel(self, x: int, y: int, color: tuple[int, int, int, int]) -> None:
        if x < 0 or y < 0 or x >= self.size or y >= self.size:
            return
        index = (y * self.size + x) * 4
        self.pixels[index : index + 4] = bytes(color)

    def fill_round_rect(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        radius: int,
        color: tuple[int, int, int, int],
    ) -> None:
        radius = max(0, min(radius, width // 2, height // 2))
        for row in range(height):
            for col in range(width):
                if _in_round_rect(col, row, width, height, radius):
                    self.set_pixel(x + col, y + row, color)


def _in_round_rect(x: int, y: int, width: int, height: int, radius: int) -> bool:
    if radius <= 0:
        return True
    centers = []
    if x < radius and y < radius:
        centers.append((radius, radius))
    elif x >= width - radius and y < radius:
        centers.append((width - radius - 1, radius))
    elif x < radius and y >= height - radius:
        centers.append((radius, height - radius - 1))
    elif x >= width - radius and y >= height - radius:
        centers.append((width - radius - 1, height - radius - 1))
    if not centers:
        return True
    cx, cy = centers[0]
    dx = x - cx
    dy = y - cy
    return dx * dx + dy * dy <= radius * radius


def draw_clipboard(canvas: Canvas, margin_ratio: float) -> None:
    size = canvas.size
    margin = int(size * margin_ratio)
    body_width = size - margin * 2
    body_height = int(body_width * 1.05)
    body_x = margin
    body_y = margin + int(size * 0.06)
    if body_y + body_height > size - int(size * 0.04):
        body_height = size - body_y - int(size * 0.04)
    radius = max(8, int(size * 0.08))
    canvas.fill_round_rect(body_x, body_y, body_width, body_height, radius, PAPER)

    clip_width = int(body_width * 0.38)
    clip_height = int(size * 0.11)
    clip_x = (size - clip_width) // 2
    clip_y = body_y - clip_height // 2
    canvas.fill_round_rect(clip_x, clip_y, clip_width, clip_height, clip_height // 2, DARK)

    hole = max(6, int(size * 0.035))
    hole_x = size // 2 - hole // 2
    hole_y = clip_y + (clip_height - hole) // 2
    canvas.fill_round_rect(hole_x, hole_y, hole, hole, hole // 2, BG)

    line_left = body_x + int(body_width * 0.16)
    line_width = int(body_width * 0.68)
    line_height = max(6, int(size * 0.025))
    gap = int(size * 0.07)
    first = body_y + int(body_height * 0.28)
    for index in range(3):
        width = line_width if index < 2 else int(line_width * 0.62)
        canvas.fill_round_rect(
            line_left,
            first + index * gap,
            width,
            line_height,
            line_height // 2,
            LINE,
        )


def downsample(source: Canvas, size: int) -> Canvas:
    if source.size == size:
        return source
    target = Canvas(size, (0, 0, 0, 0))
    scale = source.size / size
    for y in range(size):
        for x in range(size):
            x0 = int(x * scale)
            y0 = int(y * scale)
            x1 = clamp(int((x + 1) * scale), x0 + 1, source.size)
            y1 = clamp(int((y + 1) * scale), y0 + 1, source.size)
            total = [0, 0, 0, 0]
            count = 0
            for sy in range(y0, y1):
                row = sy * source.size
                for sx in range(x0, x1):
                    index = (row + sx) * 4
                    pixel = source.pixels[index : index + 4]
                    for channel in range(4):
                        total[channel] += pixel[channel]
                    count += 1
            target.set_pixel(x, y, tuple(value // count for value in total))  # type: ignore[arg-type]
    return target


def write_png(path: Path, canvas: Canvas) -> None:
    raw = bytearray()
    stride = canvas.size * 4
    for y in range(canvas.size):
        raw.append(0)
        start = y * stride
        raw.extend(canvas.pixels[start : start + stride])
    ihdr = struct.pack(">IIBBBBB", canvas.size, canvas.size, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n"
    png += _chunk(b"IHDR", ihdr)
    png += _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += _chunk(b"IEND", b"")
    path.write_bytes(png)


def _chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def render(size: int, margin_ratio: float) -> Canvas:
    canvas = Canvas(size, BG)
    draw_clipboard(canvas, margin_ratio)
    return canvas


def main() -> None:
    folder = Path(__file__).resolve().parent
    large = render(512, 0.18)
    write_png(folder / "icon.png", large)
    write_png(folder / "icon-192.png", downsample(large, 192))
    write_png(folder / "icon-maskable.png", render(512, 0.28))


if __name__ == "__main__":
    main()
