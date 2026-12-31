"""文档解析适配器：pypdf 提取 PDF 文本与页码；无文本页标记为缺失页（需 OCR）。

说明：飞书分册 10 规划使用 PyMuPDF；本环境下载 PyMuPDF 轮子过慢，改用纯 Python 的
pypdf 实现同一接口（extract_text）。替换回 PyMuPDF 只需改 _parse_pdf 一处。
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path

ALLOWED_SUFFIXES = {".pdf", ".txt", ".md"}
MIN_TEXT_CHARS = 5


class UnsupportedDocument(Exception):
    pass


class DocumentParseError(Exception):
    pass


@dataclass
class ParsedPage:
    page_no: int
    text: str
    is_missing: bool


@dataclass
class ParseResult:
    status: str  # parsed | needs_ocr
    pages: list[ParsedPage] = field(default_factory=list)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def missing_pages(self) -> list[int]:
        return [p.page_no for p in self.pages if p.is_missing]


def _parse_pdf(data: bytes) -> list[ParsedPage]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages: list[ParsedPage] = []
    for index, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        pages.append(ParsedPage(index, text, len(text) < MIN_TEXT_CHARS))
    return pages


def _parse_text(data: bytes) -> list[ParsedPage]:
    decoded = data.decode("utf-8", errors="replace")
    chunks = [chunk.strip() for chunk in decoded.split("\f")]
    return [ParsedPage(i, chunk, len(chunk) < MIN_TEXT_CHARS) for i, chunk in enumerate(chunks, 1)]


def parse_document(filename: str, data: bytes) -> ParseResult:
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise UnsupportedDocument(f"不支持的文件类型：{suffix or '无扩展名'}")
    try:
        pages = _parse_pdf(data) if suffix == ".pdf" else _parse_text(data)
    except Exception as exc:
        raise DocumentParseError(type(exc).__name__) from exc
    if not pages:
        raise DocumentParseError("文档没有可解析的页")
    status = "needs_ocr" if any(p.is_missing for p in pages) else "parsed"
    return ParseResult(status=status, pages=pages)
