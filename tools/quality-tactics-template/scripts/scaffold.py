#!/usr/bin/env python3
"""把质量属性战术模板实例化到目标项目。

用法：
    python scripts/scaffold.py --project "我的系统" --owner "张三" --out ./docs/quality
    python scripts/scaffold.py --project "我的系统" --out ./docs/quality --force
"""

from __future__ import annotations

import argparse
import datetime as dt
import shutil
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
TEMPLATES = KIT / "templates"

OUT_README = """# 质量属性工作区：{{PROJECT}}

本目录由 quality-tactics-template 生成。

## 从这里开始

1. 填 `01-context.md`：约束、驱动、明确不做什么。
2. 填 `02-scenarios.csv`：6–10 个可度量的场景（删掉示例行 EX-1/EX-2）。
3. 填 `03-tactics.csv`：每个场景 1–3 条战术，写清机制/证据/副作用。
4. 运行校验：

   ```bash
   python scripts/validate.py .
   ```

5. 用 `06-review-checklist.md` 做一次评审；
   用 `05-evaluation.md` 设计对照实验。

## 规则

- 没有证据的战术，状态不要写 `verified`。
- 没有数字的度量，不是场景，是愿望。
- 每条战术都要写副作用；没有代价的战术通常意味着你还没想清楚。
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--owner", default="待填写")
    parser.add_argument("--date", default=dt.date.today().isoformat())
    parser.add_argument("--out", required=True)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    out = Path(args.out).expanduser().resolve()
    files = sorted(TEMPLATES.glob("*"))
    if not files:
        print(f"模板目录为空：{TEMPLATES}", file=sys.stderr)
        return 1

    script_target = out / "scripts" / "validate.py"
    conflicts = [out / item.name for item in files if (out / item.name).exists()]
    if script_target.exists():
        conflicts.append(script_target)
    if conflicts and not args.force:
        print("目标已存在以下文件，未覆盖：", file=sys.stderr)
        for path in conflicts:
            print(f"  - {path}", file=sys.stderr)
        print("使用 --force 覆盖，或换一个 --out。", file=sys.stderr)
        return 1

    out.mkdir(parents=True, exist_ok=True)
    replacements = {
        "{{PROJECT}}": args.project,
        "{{OWNER}}": args.owner,
        "{{DATE}}": args.date,
        "{{NUMBER}}": "0001",
        "{{TITLE}}": "第一个关键决策",
    }
    for item in files:
        text = item.read_text(encoding="utf-8")
        for key, value in replacements.items():
            text = text.replace(key, value)
        target = out / item.name
        target.write_text(text, encoding="utf-8")
        print(f"  + {target.relative_to(out.parent) if out.parent in target.parents else target}")

    script_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(KIT / "scripts" / "validate.py", script_target)
    print(f"  + {script_target}")

    readme = OUT_README.replace("{{PROJECT}}", args.project)
    (out / "README.md").write_text(readme, encoding="utf-8")
    print(f"  + {out / 'README.md'}")

    print(f"\n已生成：{out}")
    print("下一步：")
    print(f"  1. 填 {out / '01-context.md'}")
    print(f"  2. 填 {out / '02-scenarios.csv'}（删掉 EX- 示例行）")
    print(f"  3. 填 {out / '03-tactics.csv'}")
    print(f"  4. cd {out} && python scripts/validate.py .")
    return 0


if __name__ == "__main__":
    sys.exit(main())