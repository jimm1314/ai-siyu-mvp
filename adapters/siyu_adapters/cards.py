"""中文图卡 PNG 渲染（Pillow + 系统/容器 CJK 字体，无字体时优雅降级）。

生成 1080×1440 RGB 小红书学习笔记风格卡片：
- 顶部主题条与胶囊页签 + 页码标识
- 自动按像素宽度折行的大字号中文标题
- 圆角内容白卡、要点自动分段折行与防溢出截断
- 底部 4 页进度条与学习说明注脚
产物带标准 PNG 签名与 IHDR 尺寸，保证相同输入在同字体环境下输出逐字节一致。
"""

from __future__ import annotations

import io
import os
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

CARD_WIDTH = 1080
CARD_HEIGHT = 1440
RENDERER = "pillow-cjk-v2"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# 4 套克制的莫兰迪备考笔记配色，按页码循环切换
_PALETTES: tuple[dict[str, tuple[int, int, int]], ...] = (
    {
        "bg": (250, 246, 238),
        "band": (29, 75, 88),
        "accent": (217, 107, 67),
        "accent_soft": (252, 236, 229),
        "panel": (255, 255, 255),
        "border": (228, 220, 206),
        "ink": (34, 42, 53),
        "body": (62, 72, 86),
        "muted": (146, 152, 160),
    },
    {
        "bg": (244, 248, 245),
        "band": (34, 83, 71),
        "accent": (200, 138, 46),
        "accent_soft": (250, 241, 223),
        "panel": (255, 255, 255),
        "border": (216, 228, 220),
        "ink": (31, 44, 40),
        "body": (58, 76, 70),
        "muted": (138, 153, 146),
    },
    {
        "bg": (251, 247, 243),
        "band": (43, 68, 110),
        "accent": (212, 106, 86),
        "accent_soft": (252, 236, 232),
        "panel": (255, 255, 255),
        "border": (226, 219, 212),
        "ink": (34, 44, 62),
        "body": (62, 74, 94),
        "muted": (146, 152, 164),
    },
    {
        "bg": (246, 245, 250),
        "band": (76, 61, 98),
        "accent": (217, 119, 66),
        "accent_soft": (251, 238, 229),
        "panel": (255, 255, 255),
        "border": (224, 220, 234),
        "ink": (43, 38, 56),
        "body": (74, 68, 92),
        "muted": (148, 144, 164),
    },
)

_PAGE_BADGES: dict[int, str] = {
    1: "核心痛点 · 备考切入",
    2: "分步拆解 · 方法框架",
    3: "重点清单 · 实操要点",
    4: "复盘行动 · 马上执行",
}

_FONT_CANDIDATES: tuple[str, ...] = (
    # macOS 常见中文字体（优先清晰无衬线）
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    # Linux / Debian / Ubuntu 容器常见中文字体
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    # 兜底拉丁字体
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def resolve_font_path() -> str | None:
    """按环境变量 CARD_FONT_PATH 与系统常见路径探测可用字体文件。"""
    env_font = os.environ.get("CARD_FONT_PATH", "").strip()
    if env_font and Path(env_font).is_file():
        return env_font
    for candidate in _FONT_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


@lru_cache(maxsize=32)
def _load_font(font_path: str | None, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if font_path:
        try:
            return ImageFont.truetype(font_path, size=size)
        except OSError:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _text_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> float:
    if not text:
        return 0.0
    bbox = draw.textbbox((0, 0), text, font=font)
    return float(bbox[2] - bbox[0])


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: float,
    *,
    max_lines: int,
) -> list[str]:
    """按实际像素宽度折行（兼容中英文混排），超出 max_lines 时末尾加省略号。"""
    cleaned = " ".join(text.strip().split())
    if not cleaned:
        return []
    lines: list[str] = []
    current = ""
    idx = 0
    length = len(cleaned)
    while idx < length:
        ch = cleaned[idx]
        trial = current + ch
        if current and _text_width(draw, trial, font) > max_width:
            lines.append(current.rstrip())
            if len(lines) >= max_lines:
                # 还有剩余字符，给最后一行补省略号并确保不超宽
                last = lines[-1]
                while last and _text_width(draw, last + "…", font) > max_width:
                    last = last[:-1]
                lines[-1] = (last or "") + "…"
                return lines
            current = ch.lstrip()
        else:
            current = trial
        idx += 1
    if current:
        lines.append(current.rstrip())
    return lines[:max_lines]


def _split_paragraphs(text: str) -> list[str]:
    """将正文拆成 1..6 条要点，兼顾换行与中文句号/分号。"""
    raw = (text or "").replace("\r\n", "\n").strip()
    if not raw:
        return ["按原始备考资料核对关键步骤，逐项打卡完成当日复习。"]
    blocks = [line.strip() for line in raw.split("\n") if line.strip()]
    if len(blocks) == 1 and len(blocks[0]) > 36:
        # 单行长段按中文分号或句号适度拆分成更易读的要点卡片
        parts: list[str] = []
        buf = ""
        for ch in blocks[0]:
            buf += ch
            if ch in ("。", "；", ";", "！", "？") and len(buf.strip()) >= 10:
                parts.append(buf.strip())
                buf = ""
        if buf.strip():
            parts.append(buf.strip())
        if len(parts) >= 2:
            return parts[:6]
    return blocks[:6]


def render_card(index: int, heading: str, text: str) -> bytes:
    """按 slide 页码渲染一张 1080×1440 中文排版卡片 PNG。index 取 1..9。"""
    if not isinstance(index, int) or not 1 <= index <= 9:
        raise ValueError("卡片页码必须是 1..9 的整数")

    heading = (heading or "").strip() or f"第 {index} 页重点"
    text = (text or "").strip()
    palette = _PALETTES[(index - 1) % len(_PALETTES)]
    font_path = resolve_font_path()

    img = Image.new("RGB", (CARD_WIDTH, CARD_HEIGHT), palette["bg"])
    draw = ImageDraw.Draw(img)

    font_tag = _load_font(font_path, 28)
    font_page_big = _load_font(font_path, 40)
    font_title = _load_font(font_path, 58)
    font_badge = _load_font(font_path, 26)
    font_body = _load_font(font_path, 38)
    font_foot = _load_font(font_path, 24)

    # 1. 顶部主题栏 + 装饰细条
    draw.rectangle([0, 0, CARD_WIDTH, 138], fill=palette["band"])
    draw.rectangle([0, 138, CARD_WIDTH, 148], fill=palette["accent"])

    # 顶部左侧胶囊标签
    draw.rounded_rectangle([64, 42, 368, 96], radius=27, fill=palette["accent"])
    draw.text((92, 53), "备考干货 · 笔记卡", fill=(255, 255, 255), font=font_tag)

    # 顶部右侧页码
    page_label = f"{index:02d} / 04" if index <= 4 else f"{index:02d}"
    pw = _text_width(draw, page_label, font_page_big)
    draw.text((CARD_WIDTH - 64 - pw, 44), page_label, fill=(255, 255, 255), font=font_page_big)

    # 2. 标题区（左侧竖条 + 最多 2 行大号中文标题）
    draw.rounded_rectangle([64, 198, 78, 344], radius=7, fill=palette["accent"])
    title_lines = _wrap_text(draw, heading, font_title, max_width=CARD_WIDTH - 170, max_lines=2)
    title_y = 202 if len(title_lines) == 2 else 232
    for line in title_lines:
        draw.text((104, title_y), line, fill=palette["ink"], font=font_title)
        title_y += 74

    # 3. 主内容白卡
    panel = (64, 384, CARD_WIDTH - 64, 1286)
    draw.rounded_rectangle(panel, radius=28, fill=palette["panel"], outline=palette["border"], width=3)

    # 白卡顶部阶段徽章
    badge_text = _PAGE_BADGES.get(index, f"第 {index} 页 · 备考要点")
    badge_w = _text_width(draw, badge_text, font_badge)
    draw.rounded_rectangle(
        [108, 426, 108 + badge_w + 48, 476],
        radius=25,
        fill=palette["accent_soft"],
    )
    draw.text((132, 437), badge_text, fill=palette["accent"], font=font_badge)
    draw.line([(108, 502), (CARD_WIDTH - 108, 502)], fill=palette["border"], width=2)

    # 4. 正文要点逐条排版（严格控制 y <= 1168 防止越出白卡）
    paragraphs = _split_paragraphs(text)
    cursor_y = 536
    max_body_y = 1150
    content_max_w = CARD_WIDTH - 270

    for item_idx, para in enumerate(paragraphs):
        if cursor_y + 56 > max_body_y:
            break
        remaining_lines = max(1, (max_body_y - cursor_y) // 58)
        wrapped = _wrap_text(
            draw,
            para,
            font_body,
            max_width=content_max_w,
            max_lines=min(remaining_lines, 6),
        )
        if not wrapped:
            continue
        # 左侧圆点编号
        dot_y = cursor_y + 12
        draw.ellipse([108, dot_y, 134, dot_y + 26], fill=palette["accent"])
        for line in wrapped:
            draw.text((156, cursor_y), line, fill=palette["body"], font=font_body)
            cursor_y += 58
        if item_idx < len(paragraphs) - 1:
            cursor_y += 22

    # 5. 白卡底部轻量提示条
    draw.rounded_rectangle(
        [108, 1188, CARD_WIDTH - 108, 1248],
        radius=14,
        fill=palette["bg"],
    )
    draw.text(
        (132, 1205),
        "内容源自已授权备考原稿 · 结合真题与复盘表同步使用",
        fill=palette["muted"],
        font=font_foot,
    )

    # 6. 底部 4 页进度胶囊与页标
    progress_y = 1336
    seg_w = 110
    gap = 18
    for page in range(1, 5):
        x0 = 64 + (page - 1) * (seg_w + gap)
        fill = palette["accent"] if page == index else palette["border"]
        draw.rounded_rectangle([x0, progress_y, x0 + seg_w, progress_y + 20], radius=10, fill=fill)

    foot_right = f"SLIDE {index:02d} / 04 · AI-SIYU"
    fw = _text_width(draw, foot_right, font_foot)
    draw.text((CARD_WIDTH - 64 - fw, progress_y - 4), foot_right, fill=palette["muted"], font=font_foot)

    out = io.BytesIO()
    img.save(out, format="PNG", compress_level=6)
    return out.getvalue()
