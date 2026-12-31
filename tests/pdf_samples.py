"""测试用样例文件：预生成的 PDF 夹具（样本 A 正常三页；样本 D 第 2 页无文本层）。"""

from __future__ import annotations

from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"

SAMPLE_A_PAGES = [
    "第 1 页：原创三日复习计划。第 1 页写明 10 分钟复查、25 分钟主任务、10 分钟练习，价格 1990 分。",
    "第 2 页：第 1 天 数学 25 分钟主任务 + 10 分钟练习；第 2 天 英语；第 3 天 综合。",
    "第 3 页：调整建议：错题超过 3 道时，次日复查延长到 15 分钟。",
]


def sample_a_pdf() -> bytes:
    return (FIXTURES / "sample_a.pdf").read_bytes()


def sample_d_pdf() -> bytes:
    return (FIXTURES / "sample_d.pdf").read_bytes()


def sample_text(pages: list[str]) -> bytes:
    return "\f".join(pages).encode("utf-8")
