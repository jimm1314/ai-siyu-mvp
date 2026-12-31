"""纯 Python PNG 卡片渲染（zlib + struct）：不依赖 Pillow / matplotlib。

生成 1080×1440 RGB 模板卡片：背景、顶部色带、大号页码色块（5×7 位图数字）
以及由标题与正文确定性派生的文本占位条。产物带标准 PNG 签名与 IHDR 尺寸，
可在无字体环境下稳定复现（相同输入得到相同字节）。
"""

from __future__ import annotations

import hashlib
import struct
import zlib

CARD_WIDTH = 1080
CARD_HEIGHT = 1440
RENDERER = "template-block-v1"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

_BACKGROUND = (247, 243, 232)
_BAND = (31, 78, 95)
_ACCENT = (224, 122, 95)
_PANEL = (255, 255, 255)
_INK = (43, 45, 66)
_MUTED = (196, 194, 184)

_DIGITS: dict[str, tuple[str, ...]] = {
    "0": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11111", "00010", "00100", "00010", "00001", "10001", "01110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
}


class _Canvas:
    """RGB 画布：每个像素 3 字节，按行连续存储。"""

    def __init__(self, width: int, height: int, background: tuple[int, int, int]):
        self.width = width
        self.height = height
        self.stride = width * 3
        row = bytes(background) * width
        self.pixels = bytearray(row * height)

    def fill_rect(
        self, x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int]
    ) -> None:
        x0 = max(0, min(self.width, int(x0)))
        x1 = max(0, min(self.width, int(x1)))
        y0 = max(0, min(self.height, int(y0)))
        y1 = max(0, min(self.height, int(y1)))
        if x0 >= x1 or y0 >= y1:
            return
        fill = bytes(color) * (x1 - x0)
        span = len(fill)
        stride = self.stride
        for y in range(y0, y1):
            start = y * stride + x0 * 3
            self.pixels[start : start + span] = fill

    def draw_digit(
        self, digit: str, x: int, y: int, scale: int, color: tuple[int, int, int]
    ) -> None:
        rows = _DIGITS[digit]
        for row_index, row in enumerate(rows):
            col = 0
            while col < len(row):
                if row[col] == "1":
                    start = col
                    while col < len(row) and row[col] == "1":
                        col += 1
                    self.fill_rect(
                        x + start * scale,
                        y + row_index * scale,
                        x + col * scale,
                        y + (row_index + 1) * scale,
                        color,
                    )
                else:
                    col += 1


def _chunk(kind: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(kind + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)


def _encode_png(width: int, height: int, pixels: bytes | bytearray) -> bytes:
    stride = width * 3
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # 过滤类型 0（None）
        start = y * stride
        raw.extend(pixels[start : start + stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8bit RGB，无交错
    return (
        PNG_SIGNATURE
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + _chunk(b"IEND", b"")
    )


def render_card(index: int, heading: str, text: str) -> bytes:
    """按 slide 页码渲染一张 1080×1440 卡片 PNG。index 取 1..9。"""
    if not isinstance(index, int) or not 1 <= index <= 9:
        raise ValueError("卡片页码必须是 1..9 的整数")
    heading = heading or ""
    text = text or ""

    canvas = _Canvas(CARD_WIDTH, CARD_HEIGHT, _BACKGROUND)

    # 顶部色带与分隔线
    canvas.fill_rect(0, 0, CARD_WIDTH, 180, _BAND)
    canvas.fill_rect(0, 180, CARD_WIDTH, 196, _ACCENT)

    # 顶部左侧：标题占位条（长度随标题变化）
    heading_len = max(1, len(heading.strip()))
    heading_bar_width = min(520, max(160, 60 + heading_len * 16))
    canvas.fill_rect(72, 64, 72 + heading_bar_width, 104, _PANEL)
    canvas.fill_rect(72, 120, 72 + min(heading_bar_width, 320), 136, _MUTED)

    # 右上角：大号页码色块（5×7 位图数字放大）
    block = 260
    block_x = CARD_WIDTH - block - 72
    block_y = 40
    canvas.fill_rect(block_x, block_y, block_x + block, block_y + block, _ACCENT)
    scale = 26  # 数字 130×182
    digit_w = 5 * scale
    digit_h = 7 * scale
    canvas.draw_digit(
        str(index),
        block_x + (block - digit_w) // 2,
        block_y + (block - digit_h) // 2,
        scale,
        _PANEL,
    )

    # 正文面板
    panel_x0, panel_y0, panel_x1, panel_y1 = 72, 300, CARD_WIDTH - 72, 1336
    canvas.fill_rect(panel_x0, panel_y0, panel_x1, panel_y1, _PANEL)
    border = 4
    canvas.fill_rect(panel_x0, panel_y0, panel_x1, panel_y0 + border, _MUTED)
    canvas.fill_rect(panel_x0, panel_y1 - border, panel_x1, panel_y1, _MUTED)
    canvas.fill_rect(panel_x0, panel_y0, panel_x0 + border, panel_y1, _MUTED)
    canvas.fill_rect(panel_x1 - border, panel_y0, panel_x1, panel_y1, _MUTED)

    # 面板内：小标题条
    inner_x = panel_x0 + 48
    max_width = panel_x1 - panel_x0 - 96
    title_width = min(max_width, max(140, 80 + heading_len * 20))
    canvas.fill_rect(inner_x, panel_y0 + 56, inner_x + title_width, panel_y0 + 96, _INK)
    canvas.fill_rect(inner_x, panel_y0 + 112, inner_x + 120, panel_y0 + 124, _ACCENT)

    # 面板内：正文占位条（行数与宽度由内容摘要确定性派生）
    digest = hashlib.sha256(f"{index}|{heading}|{text}".encode("utf-8")).digest()
    line_count = 4 + digest[0] % 5  # 4..8 行
    line_y = panel_y0 + 184
    for line_index in range(line_count):
        ratio = 0.42 + (digest[(line_index + 1) % len(digest)] % 53) / 100.0
        width = int(max_width * ratio)
        canvas.fill_rect(inner_x, line_y, inner_x + width, line_y + 22, _MUTED)
        line_y += 52

    # 底部：4 页进度色块，高亮当前页
    progress_y = 1372
    for page in range(1, 5):
        px0 = 72 + (page - 1) * 56
        color = _ACCENT if page == index else _MUTED
        canvas.fill_rect(px0, progress_y, px0 + 40, progress_y + 40, color)

    return _encode_png(CARD_WIDTH, CARD_HEIGHT, canvas.pixels)
