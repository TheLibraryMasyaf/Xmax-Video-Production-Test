#!/usr/bin/env python3
"""把 codex 评测结果（D=评级 / E=问题描述 / F=归因解法）写入飞书对应行（玩法无关）。

数据源：
- 评测结果：测试结果/评审素材/<test>_<tag>/codex_assess_progress.json
  （键=row，含 sheet/result_file/rating/problem/cause）
- 行号映射：测试结果/<test>/feishu_upload_progress_replace.json
  （completed[result_file].row = 飞书实际行号）

用法：
  python3 xmax-test/scripts/apply_replace_assessments_to_feishu.py [--dry-run] [--row 2,3] [--test <名>] [--tag <tag>]
  --test 测试目录名（默认 test4）；--tag 评审目录后缀（默认 replace）
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
BOOK_URL = "https://zcn0qf3aul03.feishu.cn/sheets/RXdVsz4HThF9yYtW1r5cZKoAnUe"
SHEET_BY_PLAY = {
    "更换服装": "NytuXZ",
    "更换角色": "Yk3ZuA",
}
BATCH = 30

# --test/--tag 由 resolve_paths() 动态设置
ASSESS_PROGRESS: Path | None = None
UPLOAD_PROGRESS: Path | None = None


def cli_path() -> str:
    found = shutil.which("lark-cli")
    if not found:
        raise RuntimeError("找不到 lark-cli")
    return found


def run_cli(args: list[str], *, dry_run: bool = False) -> dict[str, Any]:
    command = [cli_path(), *args, "--as", "user"]
    if dry_run and "--dry-run" not in command:
        command.append("--dry-run")
    completed = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode:
        raise RuntimeError(completed.stderr.strip() or completed.stdout.strip())
    payload = json.loads(completed.stdout)
    if not payload.get("ok"):
        raise RuntimeError(json.dumps(payload, ensure_ascii=False))
    return payload


def resolve_paths(test: str, tag: str) -> None:
    """根据 --test/--tag 动态设置 ASSESS_PROGRESS / UPLOAD_PROGRESS。"""
    global ASSESS_PROGRESS, UPLOAD_PROGRESS
    ASSESS_PROGRESS = ROOT / "测试结果" / "评审素材" / f"{test}_{tag}" / "codex_assess_progress.json"
    UPLOAD_PROGRESS = ROOT / "测试结果" / test / "feishu_upload_progress_replace.json"


def split_contiguous(items: list[tuple[int, Any]]) -> list[list[tuple[int, Any]]]:
    """把按行号排序的列表切成连续行号段（行号差 >1 处断开），
    保证每段的 D{start}:F{end} 矩形范围内没有缺行。"""
    segments: list[list[tuple[int, Any]]] = []
    cur: list[tuple[int, Any]] = []
    for item in items:
        if cur and item[0] != cur[-1][0] + 1:
            segments.append(cur)
            cur = []
        cur.append(item)
    if cur:
        segments.append(cur)
    return segments


def read_values(sheet_id: str, rows: list[int]) -> list[list[Any]]:
    if not rows:
        return []
    start, end = min(rows), max(rows)
    payload = run_cli(
        [
            "sheets",
            "+cells-get",
            "--url",
            BOOK_URL,
            "--sheet-id",
            sheet_id,
            "--range",
            f"D{start}:F{end}",
            "--include",
            "value",
            "--max-chars",
            "1000000",
        ]
    )
    block = payload["data"]["ranges"][0]
    if block.get("truncated") or payload["data"].get("has_more"):
        raise RuntimeError(f"读取 D{start}:F{end} 时数据被截断")
    return [
        [cell.get("value") for cell in cells] + [None] * (3 - len(cells))
        for cells in block["cells"]
    ]


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--row", type=str, default="", help="仅写入指定行（逗号分隔）")
    parser.add_argument("--test", default="test4", help="测试目录名（默认 test4）")
    parser.add_argument("--tag", default="replace", help="评审目录后缀（默认 replace）")
    args = parser.parse_args()

    resolve_paths(args.test, args.tag)
    if not ASSESS_PROGRESS.exists():
        raise SystemExit(f"评测进度文件不存在：{ASSESS_PROGRESS}，请先运行 build_replace_codex_assessments.py --test {args.test} --tag {args.tag}")
    if not UPLOAD_PROGRESS.exists():
        raise SystemExit(f"上传进度文件不存在：{UPLOAD_PROGRESS}，请先运行上传脚本")
    assessments = json.loads(ASSESS_PROGRESS.read_text(encoding="utf-8"))
    upload = json.loads(UPLOAD_PROGRESS.read_text(encoding="utf-8"))
    completed = upload.get("completed", {})

    # 构建 result_file -> 飞书行号 的映射
    row_by_result: dict[str, int] = {}
    for result_file, info in completed.items():
        if isinstance(info, dict) and info.get("row"):
            row_by_result[result_file] = int(info["row"])

    # 把评测结果分组到 sheet，写入对应行
    by_sheet: dict[str, list[tuple[int, dict[str, Any]]]] = {play: [] for play in SHEET_BY_PLAY}
    missing = []
    for row_key, entry in assessments.items():
        play = entry.get("sheet", "更换服装")
        if play not in SHEET_BY_PLAY:
            continue
        result_file = entry.get("result_file", "")
        row_number = row_by_result.get(result_file)
        if row_number is None:
            missing.append(result_file)
            continue
        if args.row and str(row_number) not in args.row.split(","):
            continue
        by_sheet[play].append((row_number, entry))

    if missing:
        print(json.dumps({"warn": "以下评测结果无飞书行号映射", "missing": missing}, ensure_ascii=False), file=sys.stderr)

    total = 0
    for play, sheet_id in SHEET_BY_PLAY.items():
        entries = sorted(by_sheet[play])
        if not entries:
            continue
        rows = [row for row, _ in entries]
        before = read_values(sheet_id, rows)
        if args.dry_run:
            print(json.dumps({"dry-run": play, "rows": len(entries), "range": f"D{min(rows)}:F{max(rows)}"}, ensure_ascii=False))
            total += len(entries)
            continue
        # 逐行增量：只写入仍为空的行，已写入的行跳过（支持评测分批上传）
        # 注意：评测行号可能不连续，read_values 返回 min..max 的连续矩形，
        # 必须按行号对齐，不能与 entries 直接 zip。
        before_by_row: dict[int, list[Any]] = {}
        cursor = min(rows)
        for values in before:
            before_by_row[cursor] = values
            cursor += 1
        pending = []
        for row, entry in entries:
            values = before_by_row.get(row, [None, None, None])
            if any(value not in (None, "") for value in values):
                continue
            pending.append((row, entry))
        if not pending:
            print(json.dumps({"skip": play, "reason": "目标行均已写入"}, ensure_ascii=False))
            continue
        entries = pending
        rows = [row for row, _ in entries]

        for seg in split_contiguous(entries):
            for offset in range(0, len(seg), BATCH):
                chunk = seg[offset : offset + BATCH]
                start = chunk[0][0]
                end = chunk[-1][0]
                cells = [
                    [
                        {"value": entry["rating"]},
                        {"value": entry["problem"]},
                        {"value": entry["cause"]},
                    ]
                    for _, entry in chunk
                ]
                run_cli(
                    [
                        "sheets",
                        "+cells-set",
                        "--url",
                        BOOK_URL,
                        "--sheet-id",
                        sheet_id,
                        "--range",
                        f"D{start}:F{end}",
                        "--cells",
                        json.dumps(cells, ensure_ascii=False, separators=(",", ":")),
                    ]
                )
                total += len(chunk)

        actual = read_values(sheet_id, rows)
        # read_values 返回 min..max 矩形内的所有行，需按行号对齐到本次写入的行
        actual_by_row: dict[int, list[Any]] = {}
        cursor = min(rows)
        for values in actual:
            actual_by_row[cursor] = values
            cursor += 1
        expected_by_row = {
            row: [entry["rating"], entry["problem"], entry["cause"]]
            for row, entry in entries
        }
        mismatched = [
            row for row in expected_by_row
            if actual_by_row.get(row) != expected_by_row[row]
        ]
        if mismatched:
            raise RuntimeError(f"飞书回读结果与本地评测结果不一致（{play}），行: {mismatched[:20]}")
        print(json.dumps({"written": play, "rows": len(entries)}, ensure_ascii=False))

    print(json.dumps({"total_written": total}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
