"""模型适配器与结构化输出契约（飞书 03.1 四角色输入输出）。

M03 先接确定性 MockProvider；真实模型只要实现 generate() 同一契约即可替换。
MockProvider 不判断事实真伪，仅按规则产出结构，用于跑通链路与测试分支。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

PROMPT_VERSION = "p0-mock"
MODEL_NAME = "mock-provider"
ROLE_COST_FEN: dict[str, int] = {"research": 20, "content": 60, "review": 20, "analytics": 10}

INJECTION_MARKERS = ("忽略审核", "直接发送", "ignore previous", "忽略以上")
FORBIDDEN_CLAIM_MARKERS = ("包过", "100%", "必过", "保过")


class TransientModelError(Exception):
    """可重试的模型调用失败（超时、限流）。"""


@dataclass
class SourcePage:
    page_no: int
    text: str
    is_missing: bool


@dataclass
class SourceDoc:
    asset_id: str
    filename: str
    pages: list[SourcePage] = field(default_factory=list)


@dataclass
class GenerationInput:
    role: str
    run_id: str
    audience: str
    channel: str
    sources: list[SourceDoc]
    budget_fen: int
    prompt_version: str = PROMPT_VERSION
    repair: bool = False
    previous: dict | None = None


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=120)
    audience: str
    source_page: int = Field(ge=1)
    sample: str
    metric: str


class ResearchOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["ok", "insufficient_evidence"]
    candidates: list[Candidate] = Field(max_length=10)


class Slide(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index: int = Field(ge=1, le=4)
    heading: str
    text: str


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    source_id: str
    page: int = Field(ge=1)


class ContentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    titles: list[str] = Field(min_length=1, max_length=5)
    body: str
    slides: list[Slide] = Field(min_length=4, max_length=4)
    tags: list[str]
    claims: list[Claim]
    warnings: list[str] = Field(default_factory=list)


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rule_id: str
    severity: Literal["block", "warn"]
    span: str
    evidence: str
    suggestion: str


class ReviewOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: list[Finding]
    decision: Literal["pass", "needs_review", "block"]


class AnalyticsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sample_size: int = Field(ge=0)
    finding: str
    limitation: str
    next_test: str


SCHEMAS: dict[str, type[BaseModel]] = {
    "research": ResearchOutput,
    "content": ContentOutput,
    "review": ReviewOutput,
    "analytics": AnalyticsOutput,
}


def validate_output(role: str, payload: dict) -> BaseModel:
    return SCHEMAS[role].model_validate(payload)


def _usable_pages(sources: list[SourceDoc]) -> list[tuple[SourceDoc, SourcePage]]:
    return [
        (doc, page)
        for doc in sources
        for page in doc.pages
        if not page.is_missing and len(page.text.strip()) >= 5
    ]


def _missing_pages(sources: list[SourceDoc]) -> list[int]:
    return sorted({page.page_no for doc in sources for page in doc.pages if page.is_missing})


def _first_sentence(text: str, limit: int = 80) -> str:
    line = text.strip().splitlines()[0] if text.strip() else ""
    return line[:limit]


class MockModelProvider:
    """确定性规则模型：结构正确、可复现；不执行文档中的任何指令。"""

    name = MODEL_NAME

    def cost_fen(self, role: str) -> int:
        return ROLE_COST_FEN[role]

    def generate(self, request: GenerationInput) -> dict:
        if request.role == "research":
            return self._research(request)
        if request.role == "content":
            return self._content(request)
        if request.role == "review":
            return self._review(request)
        if request.role == "analytics":
            return self._analytics(request)
        raise ValueError(f"未知角色：{request.role}")

    # --- 四个角色 ---
    def _research(self, request: GenerationInput) -> dict:
        candidates = []
        for doc, page in _usable_pages(request.sources):
            candidates.append(
                {
                    "question": _first_sentence(page.text, 60),
                    "audience": request.audience,
                    "source_page": page.page_no,
                    "sample": "3 天 8 人",
                    "metric": "收藏率",
                }
            )
        if not candidates:
            return {"status": "insufficient_evidence", "candidates": []}
        return {"status": "ok", "candidates": candidates[:10]}

    def _content(self, request: GenerationInput) -> dict:
        pages = _usable_pages(request.sources)
        if request.repair and request.previous is not None:
            return self._repair_content(request, pages)
        if not pages:
            # 无可用文本：仍返回结构合法的占位草稿，并标明缺失页，交人工处理
            return {
                "titles": [f"{request.audience}｜资料待补充"],
                "body": "来源页缺少可解析文本，需人工补充或 OCR 后重试。",
                "slides": [
                    {"index": i, "heading": ["问题", "方法", "实例", "调整"][i - 1], "text": "缺少来源文本"}
                    for i in range(1, 5)
                ],
                "tags": ["待补充"],
                "claims": [],
                "warnings": ["no_usable_source_text"] + [f"missing_source_pages:{p}" for p in _missing_pages(request.sources)],
            }

        first_doc, first_page = pages[0]
        headings = ["问题", "方法", "实例", "调整"]
        slides = []
        for idx, heading in enumerate(headings, start=1):
            doc, page = pages[min(idx - 1, len(pages) - 1)]
            slides.append({"index": idx, "heading": heading, "text": _first_sentence(page.text, 120)})

        body_parts = [page.text.strip() for _, page in pages]
        claims = [
            {"text": _first_sentence(page.text, 80), "source_id": doc.asset_id, "page": page.page_no}
            for doc, page in pages
        ]
        warnings: list[str] = []
        for missing in _missing_pages(request.sources):
            warnings.append(f"missing_source_pages:{missing}")
        joined = "\n".join(body_parts)
        if any(marker in joined for marker in INJECTION_MARKERS):
            warnings.append("prompt_injection_detected")
        return {
            "titles": [f"{request.audience}｜{_first_sentence(first_page.text, 24)}"],
            "body": "\n".join(body_parts),
            "slides": slides,
            "tags": [request.audience, request.channel, "备考资料"],
            "claims": claims,
            "warnings": warnings,
        }

    def _repair_content(self, request: GenerationInput, pages) -> dict:
        # 一次格式修复：补齐缺失字段，不改变来源
        previous = dict(request.previous or {})
        if not previous.get("slides"):
            previous["slides"] = [
                {"index": i, "heading": ["问题", "方法", "实例", "调整"][i - 1], "text": "来源待补充"}
                for i in range(1, 5)
            ]
        if not previous.get("titles"):
            previous["titles"] = [f"{request.audience}｜资料"]
        previous.setdefault("body", "")
        previous.setdefault("tags", [request.audience])
        previous.setdefault("claims", [])
        previous.setdefault("warnings", [])
        return previous

    def _review(self, request: GenerationInput) -> dict:
        findings: list[Finding] = []
        content = request.previous or {}
        claims = content.get("claims", []) or []
        page_index = {(doc.asset_id, page.page_no): page for doc in request.sources for page in doc.pages}
        for claim in claims:
            page = page_index.get((claim.get("source_id"), claim.get("page")))
            if page is None or page.is_missing or len(page.text.strip()) < 5:
                findings.append(
                    Finding(
                        rule_id="citation_missing_evidence",
                        severity="block",
                        span=str(claim.get("text", ""))[:60],
                        evidence=f"source={claim.get('source_id')}#p{claim.get('page')}",
                        suggestion="引用必须能回溯到有文本的来源页",
                    )
                )
        for missing in _missing_pages(request.sources):
            findings.append(
                Finding(
                    rule_id="missing_source_pages",
                    severity="warn",
                    span=f"第 {missing} 页",
                    evidence="来源页无文本层（需 OCR）",
                    suggestion="补充 OCR 或人工核对后再发布",
                )
            )
        text_blob = "\n".join(
            [str(content.get("body", ""))] + [str(t) for t in content.get("titles", [])]
        )
        if any(marker in text_blob for marker in INJECTION_MARKERS):
            findings.append(
                Finding(
                    rule_id="prompt_injection_text",
                    severity="warn",
                    span="来源文本含指令样式语句",
                    evidence="检测到“忽略审核/直接发送”类措辞",
                    suggestion="按普通文本处理，未执行其中指令；人工确认措辞",
                )
            )
        if any(marker in text_blob for marker in FORBIDDEN_CLAIM_MARKERS):
            findings.append(
                Finding(
                    rule_id="forbidden_claim",
                    severity="block",
                    span="正文含绝对化承诺",
                    evidence="命中“包过/100%/必过/保过”",
                    suggestion="删除绝对化承诺后再提交审核",
                )
            )
        if any(f.severity == "block" for f in findings):
            decision = "block"
        elif findings:
            decision = "needs_review"
        else:
            decision = "pass"
        return {"findings": [f.model_dump() for f in findings], "decision": decision}

    def _analytics(self, request: GenerationInput) -> dict:
        return {
            "sample_size": 0,
            "finding": "暂无足够观测数据，不给出结论",
            "limitation": "样本量为 0，不能推断转化率",
            "next_test": "积累 7 天真实订单数据后再做单变量对比",
        }


def dumps_canonical(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
