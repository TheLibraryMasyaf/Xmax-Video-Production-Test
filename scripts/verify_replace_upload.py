#!/usr/bin/env python3
"""回读校验：核对「更换服装」/「更换角色」sheet 的 A/B/C/G 列填写情况。

与 测试结果/test4/results.csv 对比：
- 每个 play 应上传其全部成功记录
- 行号从 2 开始顺序分配（第 1 行为表头）
- A=reference 视频附件、B=prompt 图片、C=文字 prompt、G=结果视频附件

用法：
  python3 xmax-test/scripts/verify_replace_upload.py [--sheet 更换服装|更换角色]
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


WORKSPACE = Path(__file__).resolve().parent.parent.parent
SPREADSHEET_TOKEN = "RXdVsz4HThF9yYtW1r5cZKoAnUe"
SHEET_BY_PLAY = {
    "更换服装": "NytuXZ",
    "更换角色": "Yk3ZuA",
}
RESULT_DIR = "测试结果/test4"
OPERATED_COLUMNS = ("A", "B", "C", "G")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--test-dir",
        type=Path,
        default=Path(RESULT_DIR),
        help="测试目录（默认：测试结果/test4）",
    )
    parser.add_argument(
        "--sheet",
        choices=tuple(SHEET_BY_PLAY),
        default=None,
        help="只校验某类玩法；缺省为全部",
    )
    return parser.parse_args()


def run_cli(cli: str, args: list[str]) -> dict[str, Any]:
    completed = subprocess.run(
        [cli, *args],
        cwd=WORKSPACE,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    stdout = completed.stdout.strip()
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"无法解析 lark-cli 输出：{stdout}\n{completed.stderr}") from exc
    if completed.returncode != 0 or not payload.get("ok"):
        raise RuntimeError(f"lark-cli 调用失败：{payload.get('error', {})}")
    return payload


def read_cells(cli: str, sheet_id: str, end_row: int) -> dict[int, dict[str, dict[str, Any]]]:
    url = (
        f"https://zcn0qf3aul03.feishu.cn/sheets/{SPREADSHEET_TOKEN}?sheet={sheet_id}"
    )
    payload = run_cli(
        cli,
        [
            "sheets",
            "+cells-get",
            "--url",
            url,
            "--sheet-id",
            sheet_id,
            "--range",
            f"A1:G{end_row}",
            "--include",
            "value,rich_text",
            "--as",
            "user",
        ],
    )
    data = payload["data"]
    item = (data.get("ranges") or [])[0]
    rows = item.get("row_indices") or []
    cols = item.get("col_indices") or []
    cells = item.get("cells") or []
    result: dict[int, dict[str, dict[str, Any]]] = {}
    for row_number, row_cells in zip(rows, cells, strict=True):
        result[int(row_number)] = {
            col: cell
            for col, cell in zip(cols, row_cells, strict=True)
            if col in OPERATED_COLUMNS
        }
    return result


def cell_summary(cell: dict[str, Any] | None) -> str:
    """返回单元格内容的可读摘要，用于诊断。"""
    if not cell:
        return "<空>"
    rt = cell.get("rich_text") or []
    if rt:
        parts = []
        for item in rt:
            kind = item.get("type")
            if kind == "attachment":
                parts.append(f"附件:{item.get('text')}")
            elif kind == "embed-image":
                parts.append("图片")
            elif kind == "text":
                parts.append(str(item.get("text"))[:20])
            else:
                parts.append(str(kind))
        return " | ".join(parts)[:60]
    value = cell.get("value")
    return str(value)[:40] if value is not None else "<空>"


def cell_has_content(cell: dict[str, Any] | None) -> bool:
    if not cell:
        return False
    if cell.get("rich_text"):
        return True
    value = cell.get("value")
    return value is not None and str(value) != ""


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = parse_args()
    cli = next(
        (c for c in ("lark-cli.cmd", "lark-cli.exe", "lark-cli") if shutil.which(c)),
        None,
    )
    if not cli:
        print("未找到 lark-cli", file=sys.stderr)
        return 1
    test_dir = WORKSPACE / args.test_dir
    with (test_dir / "results.csv").open("r", encoding="utf-8-sig", newline="") as handle:
        records = [
            row
            for row in csv.DictReader(handle)
            if row.get("status", "").strip().lower() == "success"
        ]
    # 行号不是顺序分配的，以上传进度记录的 result_file -> row 映射为准
    upload_progress = json.loads(
        (test_dir / "feishu_upload_progress_replace.json").read_text(encoding="utf-8")
    )
    completed = upload_progress.get("completed", {})
    row_by_result: dict[str, int] = {}
    for result_file, info in completed.items():
        if isinstance(info, dict) and info.get("row"):
            row_by_result[result_file] = int(info["row"])

    by_play: dict[str, list[dict[str, str]]] = {}
    for row in records:
        by_play.setdefault(row["play"], []).append(row)

    all_ok = True
    for play, group in by_play.items():
        if args.sheet and play != args.sheet:
            continue
        sheet_id = SHEET_BY_PLAY[play]
        rows_needed = [
            row_by_result[r["result_file"]]
            for r in group
            if r["result_file"] in row_by_result
        ]
        if not rows_needed:
            print(json.dumps({"play": play, "ok": False, "issues": ["无行号映射"]}, ensure_ascii=False))
            all_ok = False
            continue
        end_row = max(rows_needed)
        remote = read_cells(cli, sheet_id, end_row)
        issues: list[str] = []
        for record in group:
            row_number = row_by_result.get(record["result_file"])
            if row_number is None:
                issues.append(f"{record['result_file']} 无行号映射")
                continue
            cells = remote.get(row_number) or {}
            for col, expected in (
                ("A", record["video_file"]),
                ("C", record["prompt_text"]),
                ("G", record["result_file"]),
            ):
                if not cell_has_content(cells.get(col)):
                    issues.append(f"第{row_number}行{col}列缺失")
            if not cell_has_content(cells.get("B")):
                issues.append(f"第{row_number}行B列缺失(图片)")
        filled = sum(
            1 for row_num in rows_needed if row_num in remote and remote[row_num]
        )
        ok = not issues
        all_ok = all_ok and ok
        print(
            json.dumps(
                {
                    "play": play,
                    "sheet_id": sheet_id,
                    "expected_records": len(group),
                    "rows_filled": filled,
                    "ok": ok,
                    "issues": issues[:20],
                    "issue_count": len(issues),
                },
                ensure_ascii=False,
            )
        )
        if not ok:
            # 打印前几行样例以便诊断（用实际行号）
            for row_number in sorted(rows_needed)[:4]:
                cells = remote.get(row_number) or {}
                print(
                    f"  行{row_number}: A={cell_summary(cells.get('A'))} "
                    f"B={cell_summary(cells.get('B'))} "
                    f"C={cell_summary(cells.get('C'))} "
                    f"G={cell_summary(cells.get('G'))}",
                    file=sys.stderr,
                )
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
