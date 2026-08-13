#!/usr/bin/env python3
"""用 codex CLI（多模态）评测生成结果（玩法无关，默认以更换服装/更换角色为例）。

输入：测试结果/评审素材/<test>_<tag>/review_index.csv（每条记录一张联系图）
输出：测试结果/评审素材/<test>_<tag>/评审结果.csv（含 sheet,row,评级,问题描述,归因/解法）
进度：测试结果/评审素材/<test>_<tag>/codex_assess_progress.json

用法：
  python3 xmax-test/scripts/build_replace_codex_assessments.py [--limit N] [--offset N] [--dry-run] [--test <名>] [--tag <tag>]
  --test 测试目录名（默认 test4）；--tag 评审目录后缀（默认 replace）
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
CODEX = "/Applications/ChatGPT.app/Contents/Resources/codex"

GRADES = ("优秀", "良好", "合格", "不合格")

# --test/--tag 由 resolve_paths() 动态设置
OUT_DIR: Path | None = None
INDEX_CSV: Path | None = None
OUTPUT_CSV: Path | None = None
PROGRESS: Path | None = None

SYSTEM_PROMPT = """你是一位专业的舞蹈/手势生成效果评测专家。下面是本测试的一条记录联系图，布局固定：
- 左侧：PROMPT 素材（图片或视频抽帧，表示要参照/替换成的目标）
- 中间：REFERENCE 原视频抽帧（3帧，人物动作来源）
- 右侧：RESULT 生成结果视频抽帧（6帧，从结果中按时间等间隔抽取）

请根据"舞蹈（全身）/手势舞"相同的评测标准，对生成结果给出四档评级：
- 优秀：人物/服装替换准确，动作完整连贯，人物一致性高，无明显瑕疵
- 良好：整体效果良好，有轻微瑕疵（如1-2次轻微卡顿、细节略有变化），不影响观感
- 合格：有明显缺陷但不完全失败（如数秒卡顿、动作有缺失、人物略有漂移）
- 不合格：严重失败（如人物/服装未替换、人物不一致、视频严重截断、多次长时间卡顿停帧、主体消失等）

请严格输出一个 JSON 对象，不要输出其他任何文字，格式如下：
{"rating":"优秀|良好|合格|不合格","problem":"一句话描述主要问题（无问题则写'无明显问题'）","cause":"归因/解法（100字内，指出是reference/prompt/模型哪方面原因及改进方向）"}"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=0, help="只评测前 N 条")
    parser.add_argument("--offset", type=int, default=0, help="跳过前 N 条")
    parser.add_argument("--dry-run", action="store_true", help="不调用 codex，仅打印将评测的条目")
    parser.add_argument("--test", default="test4", help="测试目录名（默认 test4）")
    parser.add_argument("--tag", default="replace", help="评审目录后缀（默认 replace）")
    return parser.parse_args()


def resolve_paths(test: str, tag: str) -> None:
    """根据 --test/--tag 动态设置 OUT_DIR / INDEX_CSV / OUTPUT_CSV / PROGRESS。"""
    global OUT_DIR, INDEX_CSV, OUTPUT_CSV, PROGRESS
    OUT_DIR = ROOT / "测试结果" / "评审素材" / f"{test}_{tag}"
    INDEX_CSV = OUT_DIR / "review_index.csv"
    OUTPUT_CSV = OUT_DIR / "评审结果.csv"
    PROGRESS = OUT_DIR / "codex_assess_progress.json"


def load_index() -> list[dict[str, str]]:
    with INDEX_CSV.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def load_progress() -> dict[str, dict[str, Any]]:
    if PROGRESS.exists():
        return json.loads(PROGRESS.read_text(encoding="utf-8"))
    return {}


def save_progress(progress: dict[str, dict[str, Any]]) -> None:
    temporary = PROGRESS.with_suffix(".tmp")
    temporary.write_text(json.dumps(progress, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, PROGRESS)


def call_codex(image_path: Path) -> dict[str, Any]:
    """调用 codex CLI 对联系图做多模态评测，返回解析后的 JSON。"""
    completed = subprocess.run(
        [
            CODEX,
            "exec",
            "--skip-git-repo-check",
            "-i",
            str(image_path),
            "--sandbox",
            "read-only",
            SYSTEM_PROMPT,
        ],
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
        timeout=180,
    )
    output = (completed.stdout or "") + (completed.stderr or "")
    start = output.find("{")
    if start == -1:
        raise ValueError(f"codex 输出中未找到 JSON：{output[:400]}")
    try:
        data, _ = json.JSONDecoder().raw_decode(output[start:])
    except json.JSONDecodeError as exc:
        raise ValueError(f"codex JSON 解析失败：{exc}\n{output[:400]}") from exc
    rating = str(data.get("rating", "")).strip()
    if rating not in GRADES:
        raise ValueError(f"评级不在四档内：{rating!r}（{output[:400]}）")
    return {
        "rating": rating,
        "problem": str(data.get("problem", "")).strip(),
        "cause": str(data.get("cause", "")).strip(),
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    args = parse_args()
    resolve_paths(args.test, args.tag)
    if not INDEX_CSV.exists():
        print(json.dumps({"error": f"review_index.csv 不存在：{INDEX_CSV}，请先运行 build_replace_review_sheets.mjs --test {args.test} --tag {args.tag}"}, ensure_ascii=False))
        return 1
    rows = load_index()
    if args.offset:
        rows = rows[args.offset :]
    if args.limit:
        rows = rows[: args.limit]

    progress = load_progress()
    pending = [row for row in rows if row["row"] not in progress]
    print(json.dumps({"total": len(rows), "done": len(rows) - len(pending), "pending": len(pending)}, ensure_ascii=False))

    if args.dry_run:
        for row in pending[:3]:
            print(json.dumps({"row": row["row"], "sheet": row["sheet"], "batch": row["batch_file"]}, ensure_ascii=False))
        return 0

    for i, row in enumerate(pending, 1):
        row_number = row["row"]
        batch_file = ROOT / row["batch_file"]
        if not batch_file.exists():
            print(json.dumps({"skip": row_number, "reason": "联系图不存在"}, ensure_ascii=False), file=sys.stderr)
            continue
        try:
            result = call_codex(batch_file)
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"failed": row_number, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
            time.sleep(2)
            continue
        progress[row_number] = {"sheet": row["sheet"], "result_file": row["result_file"], **result}
        save_progress(progress)
        print(json.dumps({"assessed": row_number, "rating": result["rating"]}, ensure_ascii=False))
        time.sleep(1)

    # 汇总输出 CSV
    all_rows = load_index()
    fields = ["sheet", "row", "result_file", "rating", "problem", "cause"]
    with OUTPUT_CSV.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in all_rows:
            entry = progress.get(row["row"])
            writer.writerow(
                {
                    "sheet": row["sheet"],
                    "row": row["row"],
                    "result_file": row["result_file"],
                    "rating": entry["rating"] if entry else "",
                    "problem": entry["problem"] if entry else "",
                    "cause": entry["cause"] if entry else "",
                }
            )
    from collections import Counter

    counts = Counter(entry["rating"] for entry in progress.values())
    print(json.dumps({"done": len(progress), "grades": dict(counts)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
