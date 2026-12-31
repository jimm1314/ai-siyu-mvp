"""模型适配器与结构契约单测（四角色 + 校验失败）。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from siyu_adapters.model import (
    GenerationInput,
    MockModelProvider,
    SourceDoc,
    SourcePage,
    validate_output,
)


def _sources() -> list[SourceDoc]:
    return [
        SourceDoc(
            asset_id="asset-1",
            filename="sample.pdf",
            pages=[
                SourcePage(1, "第 1 页：10 分钟复查、25 分钟主任务、10 分钟练习。", False),
                SourcePage(2, "第 2 页：第 1 天数学，第 2 天英语，第 3 天综合。", False),
                SourcePage(3, "第 3 页：错题超过 3 道时延长复查。", False),
            ],
        )
    ]


def _request(role: str, **kwargs) -> GenerationInput:
    return GenerationInput(
        role=role, run_id="r1", audience="在职备考", channel="xiaohongshu", sources=_sources(), budget_fen=200, **kwargs
    )


def test_research_returns_candidates_from_pages() -> None:
    out = validate_output("research", MockModelProvider().generate(_request("research"))).model_dump()
    assert out["status"] == "ok"
    assert len(out["candidates"]) == 3
    assert out["candidates"][0]["source_page"] == 1


def test_research_reports_insufficient_evidence_without_usable_pages() -> None:
    request = _request("research")
    request.sources = [SourceDoc("a", "d.pdf", [SourcePage(1, "", True)])]
    out = MockModelProvider().generate(request)
    assert out == {"status": "insufficient_evidence", "candidates": []}


def test_content_returns_four_slides_and_claims_per_page() -> None:
    content = validate_output("content", MockModelProvider().generate(_request("content"))).model_dump()
    assert [s["index"] for s in content["slides"]] == [1, 2, 3, 4]
    assert [c["page"] for c in content["claims"]] == [1, 2, 3]
    assert content["warnings"] == []


def test_review_passes_clean_content() -> None:
    provider = MockModelProvider()
    content = provider.generate(_request("content"))
    review = validate_output("review", provider.generate(_request("review", previous=content))).model_dump()
    assert review["decision"] == "pass"
    assert review["findings"] == []


def test_review_blocks_forbidden_claim() -> None:
    provider = MockModelProvider()
    content = provider.generate(_request("content"))
    content["body"] = content["body"] + "\n本课程包过。"
    review = provider.generate(_request("review", previous=content))
    assert review["decision"] == "block"
    assert any(f["rule_id"] == "forbidden_claim" and f["severity"] == "block" for f in review["findings"])


def test_review_blocks_claim_pointing_to_missing_page() -> None:
    provider = MockModelProvider()
    content = provider.generate(_request("content"))
    content["claims"].append({"text": "第 2 页结论", "source_id": "asset-1", "page": 9})
    review = provider.generate(_request("review", previous=content))
    assert review["decision"] == "block"
    assert review["findings"][0]["rule_id"] == "citation_missing_evidence"


def test_analytics_admits_insufficient_data() -> None:
    out = validate_output("analytics", MockModelProvider().generate(_request("analytics"))).model_dump()
    assert out["sample_size"] == 0
    assert "不能推断" in out["limitation"]


def test_invalid_payload_is_rejected_by_schema() -> None:
    with pytest.raises(ValidationError):
        validate_output("content", {"titles": [], "body": "", "slides": [], "tags": [], "claims": []})


def test_content_repair_fills_missing_fields() -> None:
    request = _request("content", repair=True, previous={"titles": ["标题"], "body": "正文"})
    repaired = validate_output("content", MockModelProvider().generate(request)).model_dump()
    assert len(repaired["slides"]) == 4
    assert repaired["titles"] == ["标题"]
