#!/usr/bin/env python3
"""校验质量属性场景与战术矩阵。

用法：
    python scripts/validate.py <项目质量目录> [--strict] [--json]

检查：
- 必需的列与非空字段
- 场景 ID 唯一、属性合法
- 每个场景至少一条战术
- 战术引用的场景存在且属性一致
- implemented/verified 的战术必须有证据
- 度量中没有数字 → 警告（--strict 时升级为错误）
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ATTRIBUTES = {
    "可用性", "可部署性", "能源效率", "可集成性", "可修改性",
    "性能", "安全性", "防护性", "可测试性", "易用性", "可监控性",
}
ATTRIBUTE_ALIASES = {
    "availability": "可用性",
    "deployability": "可部署性",
    "energy": "能源效率",
    "energy efficiency": "能源效率",
    "integrability": "可集成性",
    "interoperability": "可集成性",
    "modifiability": "可修改性",
    "performance": "性能",
    "security": "安全性",
    "safety": "防护性",
    "protection": "防护性",
    "testability": "可测试性",
    "usability": "易用性",
    "monitorability": "可监控性",
}


def canonical_attribute(value: str) -> str:
    value = (value or "").strip()
    return ATTRIBUTE_ALIASES.get(value.lower(), value)
SCENARIO_REQUIRED = [
    "id", "attribute", "source", "stimulus", "artifact",
    "environment", "response", "measure", "priority", "status",
]
TACTIC_REQUIRED = [
    "scenario_id", "attribute", "tactic", "mechanism", "component",
    "evidence", "target", "side_effect", "status", "owner",
]
SCENARIO_STATUS = {"planned", "implemented", "verified", "retired"}
TACTIC_STATUS = {"planned", "implemented", "verified", "retired"}
PLACEHOLDERS = {"", "-", "tbd", "todo", "待补", "待定"}


def find_file(root: Path, names: tuple[str, ...]) -> Path:
    """兼容模板编号命名（02/03）与简短命名。"""
    for name in names:
        candidate = root / name
        if candidate.exists():
            return candidate
    return root / names[0]


def load_csv(path: Path) -> tuple[list[dict], list[str]]:
    if not path.exists():
        return [], [f"缺少文件：{path}"]
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = [{(k or "").strip(): (v or "").strip() for k, v in row.items()} for row in reader]
        header = [h.strip() for h in (reader.fieldnames or [])]
    return rows, header


def validate(root: Path, strict: bool = False) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    scenario_path = find_file(root, ("02-scenarios.csv", "scenarios.csv"))
    tactic_path = find_file(root, ("03-tactics.csv", "tactics.csv"))
    scenarios, scenario_header = load_csv(scenario_path)
    tactics, tactic_header = load_csv(tactic_path)

    for column in SCENARIO_REQUIRED:
        if column not in scenario_header:
            errors.append(f"scenarios.csv 缺少列：{column}")
    for column in TACTIC_REQUIRED:
        if column not in tactic_header:
            errors.append(f"tactics.csv 缺少列：{column}")

    scenarios = [row for row in scenarios if row.get("id") and not row["id"].startswith("EX-")]
    tactics = [row for row in tactics if row.get("scenario_id") and not row["scenario_id"].startswith("EX-")]

    seen: set[str] = set()
    scenario_map: dict[str, dict] = {}
    for index, row in enumerate(scenarios, start=2):
        sid = row["id"]
        if sid in seen:
            errors.append(f"scenarios.csv 第 {index} 行：ID 重复 {sid}")
        seen.add(sid)
        scenario_map[sid] = row
        for column in SCENARIO_REQUIRED:
            if row.get(column, "") in PLACEHOLDERS:
                errors.append(f"{sid}：字段 {column} 为空")
        if canonical_attribute(row.get("attribute")) not in ATTRIBUTES:
            errors.append(f"{sid}：未知属性 {row.get('attribute')!r}")
        if row.get("status") not in SCENARIO_STATUS:
            errors.append(f"{sid}：非法状态 {row.get('status')!r}")
        if row.get("status") != "retired" and not re.search(r"\d", row.get("measure", "")):
            warnings.append(f"{sid}：度量中没有数字/单位，评审时会被追问：{row.get('measure')}")

    by_scenario: dict[str, list[dict]] = defaultdict(list)
    for index, row in enumerate(tactics, start=2):
        sid = row["scenario_id"]
        by_scenario[sid].append(row)
        for column in TACTIC_REQUIRED:
            if row.get(column, "") in PLACEHOLDERS and column != "owner":
                errors.append(f"tactics.csv 第 {index} 行（{sid}）：字段 {column} 为空")
        if sid not in scenario_map:
            errors.append(f"tactics.csv 第 {index} 行：引用了不存在的场景 {sid}")
            continue
        if canonical_attribute(row.get("attribute")) != canonical_attribute(scenario_map[sid].get("attribute")):
            errors.append(
                f"{sid}：战术属性 {row.get('attribute')!r} 与场景属性 {scenario_map[sid].get('attribute')!r} 不一致"
            )
        if row.get("status") not in TACTIC_STATUS:
            errors.append(f"{sid}：战术状态非法 {row.get('status')!r}")
        if row.get("status") in {"implemented", "verified"} and row.get("evidence", "") in PLACEHOLDERS:
            errors.append(f"{sid} / {row.get('tactic')}：状态为 {row.get('status')} 但没有证据")
        if row.get("status") == "verified" and not row.get("owner"):
            warnings.append(f"{sid} / {row.get('tactic')}：已验证但没有 owner")

    for sid, row in scenario_map.items():
        if row.get("status") == "retired":
            continue
        if not by_scenario.get(sid):
            errors.append(f"{sid}：没有任何战术")

    coverage = []
    for attribute in sorted(ATTRIBUTES):
        related = [row for row in scenarios if canonical_attribute(row.get("attribute")) == attribute]
        related_tactics = [row for row in tactics if canonical_attribute(row.get("attribute")) == attribute]
        verified = sum(1 for row in related_tactics if row.get("status") == "verified")
        if related:
            coverage.append(
                {
                    "attribute": attribute,
                    "scenarios": len(related),
                    "tactics": len(related_tactics),
                    "verified": verified,
                    "status": "ok" if verified else "no-evidence",
                }
            )

    if not scenarios:
        warnings.append("还没有任何质量属性场景：先填 02-scenarios.csv，再谈战术")

    if strict:
        errors.extend(warnings)
        warnings = []

    return {
        "root": str(root),
        "scenarios": len(scenarios),
        "tactics": len(tactics),
        "errors": errors,
        "warnings": warnings,
        "coverage": coverage,
        "status_counts": dict(Counter(row.get("status") for row in scenarios)),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", nargs="?", default=".")
    parser.add_argument("--strict", action="store_true", help="把警告升级为错误")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args()

    report = validate(Path(args.root), strict=args.strict)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"目录：{report['root']}")
        print(f"场景：{report['scenarios']}　战术：{report['tactics']}　状态：{report['status_counts']}")
        if report["coverage"]:
            print("\n覆盖：")
            for row in report["coverage"]:
                flag = "OK " if row["status"] == "ok" else "!! "
                print(f"  {flag}{row['attribute']:<6} 场景 {row['scenarios']}  战术 {row['tactics']}  已验证 {row['verified']}")
        if report["errors"]:
            print(f"\n错误 {len(report['errors'])}：")
            for item in report["errors"]:
                print(f"  - {item}")
        if report["warnings"]:
            print(f"\n警告 {len(report['warnings'])}：")
            for item in report["warnings"]:
                print(f"  - {item}")
        print("\n结果：" + ("通过" if not report["errors"] else "未通过"))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())