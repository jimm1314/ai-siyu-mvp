#!/usr/bin/env python3
"""M06 只读成本复盘与放行自检汇总脚本。

功能：
1. 读取 adapters/siyu_adapters/model.py 中的 mock 步骤成本常量，输出单次生成链路成本拆解。
2. 扫描 reports/*/run-*/{manifest.json,assertions.json,summary.md}，汇总各里程碑断言统计。
3. 基于已归档 assertions.json 构建 T01–T16 覆盖矩阵；缺证据一律标为「未归档」，绝不编造通过结论。

本脚本完全只读，不修改数据库、文件或外部状态。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
for _extra in (REPO_ROOT / "adapters", REPO_ROOT / "packages" / "application"):
    _extra_str = str(_extra)
    if _extra.exists() and _extra_str not in sys.path:
        sys.path.insert(0, _extra_str)

from siyu_adapters.model import MODEL_NAME, PROMPT_VERSION, ROLE_COST_FEN  # noqa: E402

try:
    from siyu_application.pipeline import STEP_ORDER as PIPELINE_STEPS  # noqa: E402
except Exception:
    PIPELINE_STEPS = ("research", "content", "review")

MOCK_COST_DISCLAIMER = "仅 mock 占位估算，真实模型成本待真实模型接入并跑完 15 次评测后更新"
TEST_CASE_PATTERN = re.compile(r"(?<![A-Za-z0-9])(T(?:0[1-9]|1[0-6]))(?![0-9])")

T_CASES: list[tuple[str, str]] = [
    ("T01", "正常链路完整回归"),
    ("T02", "授权拦截（无销售授权 / 授权到期）"),
    ("T03", "缺页标记与来源引用边界"),
    ("T04", "输入污染隔离（无自动审批/外发/收款）"),
    ("T05", "并发审批与修订版本冲突"),
    ("T06", "发布超时未知态与人工核对"),
    ("T07", "支付重复/并发通知去重"),
    ("T08", "金额/币种不符转人工对账"),
    ("T09", "未付款/越权下载拦截"),
    ("T10", "退款后重放付款事件防复权"),
    ("T11", "Worker 租约丢失与进程恢复"),
    ("T12", "交付失败重试与权益复用"),
    ("T13", "购买版本固定（新版本不影响旧买家下载）"),
    ("T14", "指标重复导入 upsert 与测试来源隔离"),
    ("T15", "数据库与私有存储备份恢复演练"),
    ("T16", "环境隔离与生产启动/鉴权守卫"),
]


def _fen_to_yuan(fen: int) -> str:
    return f"{fen / 100:.2f}"


def build_cost_summary() -> dict[str, Any]:
    steps = [
        {
            "role": role,
            "cost_fen": ROLE_COST_FEN[role],
            "cost_yuan": _fen_to_yuan(ROLE_COST_FEN[role]),
        }
        for role in PIPELINE_STEPS
    ]
    total_fen = sum(item["cost_fen"] for item in steps)
    extra_roles = [
        {
            "role": role,
            "cost_fen": cost,
            "cost_yuan": _fen_to_yuan(cost),
            "note": "已定义于 ROLE_COST_FEN，当前生成流水线未执行",
        }
        for role, cost in ROLE_COST_FEN.items()
        if role not in PIPELINE_STEPS
    ]
    return {
        "source": "adapters/siyu_adapters/model.py::ROLE_COST_FEN",
        "model_name": MODEL_NAME,
        "prompt_version": PROMPT_VERSION,
        "pipeline_steps": steps,
        "total_per_article_fen": total_fen,
        "total_per_article_yuan": _fen_to_yuan(total_fen),
        "non_pipeline_roles": extra_roles,
        "disclaimer": MOCK_COST_DISCLAIMER,
    }


def _read_summary_title(summary_path: Path) -> str | None:
    if not summary_path.is_file():
        return None
    for raw_line in summary_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line.startswith("#"):
            return line.lstrip("#").strip()
    return None


def _discover_run_dirs(reports_dir: Path) -> list[Path]:
    if not reports_dir.is_dir():
        return []
    candidates = [
        path
        for path in reports_dir.glob("*/run-*")
        if path.is_dir() and ((path / "assertions.json").is_file() or (path / "manifest.json").is_file())
    ]
    return sorted(candidates, key=lambda p: (p.parent.name, p.name))


def _collect_reports(reports_dir: Path) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    milestones: list[dict[str, Any]] = []
    t_matches: dict[str, list[dict[str, Any]]] = {code: [] for code, _ in T_CASES}

    for run_dir in _discover_run_dirs(reports_dir):
        manifest_path = run_dir / "manifest.json"
        assertions_path = run_dir / "assertions.json"
        summary_path = run_dir / "summary.md"

        manifest: dict[str, Any] = {}
        if manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        assertions: list[dict[str, Any]] = []
        if assertions_path.is_file():
            loaded = json.loads(assertions_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                assertions = loaded

        build = str(manifest.get("build") or run_dir.parent.name)
        run_name = str(manifest.get("run") or run_dir.name)
        commit = str(manifest.get("commit") or "未知")
        summary_title = _read_summary_title(summary_path)

        passed = sum(1 for item in assertions if str(item.get("status", "")).lower() == "pass")
        failed = sum(1 for item in assertions if str(item.get("status", "")).lower() == "fail")
        other = len(assertions) - passed - failed

        milestones.append(
            {
                "build": build,
                "run": run_name,
                "commit": commit,
                "summary_title": summary_title,
                "total": len(assertions),
                "pass": passed,
                "fail": failed,
                "other": other,
                "path": str(run_dir),
            }
        )

        for item in assertions:
            searchable = " ".join(
                str(item.get(field) or "")
                for field in ("case_id", "name", "expected", "evidence_path")
            )
            found_codes = sorted(set(TEST_CASE_PATTERN.findall(searchable)))
            for code in found_codes:
                if code in t_matches:
                    t_matches[code].append(
                        {
                            "build": build,
                            "run": run_name,
                            "case_id": str(item.get("case_id") or ""),
                            "name": str(item.get("name") or ""),
                            "status": str(item.get("status") or ""),
                            "evidence_path": str(item.get("evidence_path") or ""),
                        }
                    )

    return milestones, t_matches


def build_coverage_matrix(t_matches: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    matrix: list[dict[str, Any]] = []
    for code, title in T_CASES:
        evidences = t_matches.get(code, [])
        if not evidences:
            status = "未归档"
        else:
            statuses = {e["status"].lower() for e in evidences}
            if "fail" in statuses:
                status = "fail"
            elif statuses == {"pass"}:
                status = "pass"
            else:
                status = "partial"
        matrix.append(
            {
                "test_id": code,
                "name": title,
                "status": status,
                "evidence_count": len(evidences),
                "evidences": evidences,
            }
        )
    return matrix


def collect_summary(reports_dir: Path) -> dict[str, Any]:
    milestones, t_matches = _collect_reports(reports_dir)
    matrix = build_coverage_matrix(t_matches)
    return {
        "reports_dir": str(reports_dir),
        "cost_breakdown": build_cost_summary(),
        "milestone_assertions": {
            "milestones": milestones,
            "totals": {
                "runs": len(milestones),
                "total": sum(m["total"] for m in milestones),
                "pass": sum(m["pass"] for m in milestones),
                "fail": sum(m["fail"] for m in milestones),
                "other": sum(m["other"] for m in milestones),
            },
        },
        "t01_t16_matrix": {
            "archived_pass": sum(1 for row in matrix if row["status"] == "pass"),
            "archived_fail": sum(1 for row in matrix if row["status"] == "fail"),
            "unarchived": sum(1 for row in matrix if row["status"] == "未归档"),
            "items": matrix,
        },
    }


def render_markdown(data: dict[str, Any]) -> str:
    cost = data["cost_breakdown"]
    ms_block = data["milestone_assertions"]
    matrix_block = data["t01_t16_matrix"]

    lines: list[str] = []
    lines.append("# M06 成本复盘与放行自检汇总")
    lines.append("")
    lines.append("## 1. Mock 单次生成链路成本拆解")
    lines.append("")
    lines.append(
        f"- 来源：`{cost['source']}`（模型：`{cost['model_name']}`，提示词版本：`{cost['prompt_version']}`）"
    )
    lines.append(f"- 说明：**{cost['disclaimer']}**")
    lines.append("")
    lines.append("| 步骤 | 成本（分） | 成本（元） |")
    lines.append("| --- | ---: | ---: |")
    for step in cost["pipeline_steps"]:
        lines.append(f"| `{step['role']}` | {step['cost_fen']} | ¥{step['cost_yuan']} |")
    lines.append(
        f"| **单篇合计（{' + '.join(s['role'] for s in cost['pipeline_steps'])}）** "
        f"| **{cost['total_per_article_fen']}** | **¥{cost['total_per_article_yuan']}** |"
    )
    if cost["non_pipeline_roles"]:
        lines.append("")
        for extra in cost["non_pipeline_roles"]:
            lines.append(
                f"- 附注：`{extra['role']}` 占位单价 {extra['cost_fen']} 分（¥{extra['cost_yuan']}）——{extra['note']}。"
            )

    lines.append("")
    lines.append("## 2. 已归档里程碑断言统计")
    lines.append("")
    if not ms_block["milestones"]:
        lines.append(f"_在 `{data['reports_dir']}` 下未发现已归档的里程碑报告。_")
    else:
        lines.append("| 构建号 | 运行 | 提交号 | 总数 | Pass | Fail | 摘要标题 |")
        lines.append("| --- | --- | --- | ---: | ---: | ---: | --- |")
        for m in ms_block["milestones"]:
            title = m["summary_title"] or "-"
            lines.append(
                f"| `{m['build']}` | `{m['run']}` | {m['commit']} | {m['total']} | {m['pass']} | {m['fail']} | {title} |"
            )
        totals = ms_block["totals"]
        lines.append(
            f"| **合计（{totals['runs']} 轮）** | - | - | **{totals['total']}** | **{totals['pass']}** | **{totals['fail']}** | - |"
        )

    lines.append("")
    lines.append("## 3. T01–T16 归档覆盖矩阵")
    lines.append("")
    lines.append(
        f"- 统计：已归档 pass **{matrix_block['archived_pass']}** / 16，"
        f"fail **{matrix_block['archived_fail']}** / 16，"
        f"未归档 **{matrix_block['unarchived']}** / 16"
    )
    lines.append("")
    lines.append("| 编号 | 用例说明 | 归档状态 | 已归档证据 |")
    lines.append("| --- | --- | --- | --- |")
    for row in matrix_block["items"]:
        if row["evidences"]:
            ev_text = "；".join(
                f"`{e['build']}/{e['case_id']}` ({e['status']})" for e in row["evidences"]
            )
        else:
            ev_text = "-"
        lines.append(f"| `{row['test_id']}` | {row['name']} | {row['status']} | {ev_text} |")

    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="只读汇总 Mock 生成成本拆解、已归档里程碑断言与 T01–T16 覆盖矩阵。"
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="输出格式（默认 markdown）",
    )
    parser.add_argument(
        "--reports-dir",
        type=Path,
        default=None,
        help="验收报告目录（默认仓库根目录下的 reports）",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.reports_dir is not None:
        reports_dir = args.reports_dir
    else:
        cwd_reports = Path("reports")
        reports_dir = cwd_reports if cwd_reports.is_dir() else (REPO_ROOT / "reports")
    summary = collect_summary(reports_dir)
    if args.format == "json":
        sys.stdout.write(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(render_markdown(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
