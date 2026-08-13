#!/usr/bin/env python3
"""从"线上视频玩法汇总"提取"更换服装"/"更换角色" sheet 的可用 prompt 图片素材并下载。

- 更换服装 sheet (f34ebb): F 列 = prompt图片素材, H 列 = 是否可用
- 更换角色 sheet (mzJoay): E 列 = prompt素材,    H 列 = 是否可用
命名: cloth_rowXXX.<ext> / char_rowXXX.<ext>
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent.parent
SPREADSHEET_TOKEN = "Yf6xsc6sJh1TI0t2hyccyhvQnLf"
SHEET_CLOTH = "f34ebb"   # 更换服装
SHEET_CHAR = "mzJoay"    # 更换角色
CLOTH_DIR = ROOT / "prompt素材图片-服装"
CHAR_DIR = ROOT / "prompt素材图片-人物"
MANIFEST = ROOT / "prompt素材图片-替换测试下载清单.csv"


def run_cli(args: list[str]) -> dict:
    completed = subprocess.run(
        ["lark-cli", *args, "--as", "user"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    stdout = completed.stdout.strip()
    if completed.returncode:
        raise RuntimeError(completed.stderr.strip() or stdout)
    try:
        result = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"无法解析输出: {stdout[:300]}") from exc
    if not result.get("ok"):
        raise RuntimeError(json.dumps(result, ensure_ascii=False)[:500])
    return result


def column_range(start: str, end: str) -> list[str]:
    """展开列区间, 如 A:H -> [A, B, ..., H]。"""
    out = []
    cur = start
    while True:
        out.append(cur)
        if cur == end:
            return out
        # 递增列字母
        chars = list(cur)
        i = len(chars) - 1
        while i >= 0:
            if chars[i] != "Z":
                chars[i] = chr(ord(chars[i]) + 1)
                break
            chars[i] = "A"
            i -= 1
        if i < 0:
            chars.insert(0, "A")
        cur = "".join(chars)


def read_sheet(sheet_id: str, columns: str, max_row: int) -> list[dict]:
    """读取 sheet 指定列范围, 返回每行 {col_letter: cell}。columns 形如 'A:H'。"""
    start_col, end_col = columns.split(":")
    letters = list(column_range(start_col, end_col))
    result = run_cli(
        [
            "sheets",
            "+cells-get",
            "--spreadsheet-token",
            SPREADSHEET_TOKEN,
            "--sheet-id",
            sheet_id,
            "--range",
            f"{start_col}1:{end_col}{max_row}",
        ]
    )
    ranges = result["data"]["ranges"]
    if not ranges:
        return []
    cells = ranges[0]["cells"]
    rows = []
    for row in cells:
        entry: dict[str, dict] = {}
        for letter, cell in zip(letters, row):
            entry[letter] = cell
        rows.append(entry)
    return rows


def cell_value(cell: dict) -> str:
    value = cell.get("value")
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def cell_image_token(cell: dict) -> str:
    """提取单元格内 embed-image 的 image_token。"""
    rich = cell.get("rich_text") or []
    for item in rich:
        if isinstance(item, dict) and item.get("type") == "embed-image":
            return str(item.get("image_token") or "")
    return ""


def cell_image_name(cell: dict) -> str:
    rich = cell.get("rich_text") or []
    for item in rich:
        if isinstance(item, dict) and item.get("type") == "embed-image":
            return str(item.get("image_name") or "")
    return ""


def download_image(token: str, output: Path, retries: int = 3) -> str:
    if output.is_file() and output.stat().st_size > 0:
        return "已存在"
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(output.name + ".part")
    if partial.exists():
        partial.unlink()
    for attempt in range(1, retries + 1):
        try:
            result = run_cli(
                [
                    "docs",
                    "+media-download",
                    "--token",
                    token,
                    "--output",
                    os.fspath(partial.relative_to(ROOT)),
                    "--overwrite",
                ]
            )
            if not partial.is_file() or partial.stat().st_size == 0:
                raise RuntimeError(f"下载结果为空: {json.dumps(result, ensure_ascii=False)[:200]}")
            # 若下载生成了带扩展名的文件而非 .part, 处理一下
            actual = partial
            partial.replace(output)
            return f"已下载 ({output.stat().st_size} bytes)"
        except Exception as exc:  # noqa: BLE001
            if partial.exists():
                partial.unlink()
            if attempt == retries:
                raise RuntimeError(f"下载失败 {token}: {exc}") from exc
            time.sleep(attempt * 2)
    raise AssertionError("unreachable")


def collect(sheet_id: str, image_col: str, prefix: str, target_dir: Path, max_row: int = 230) -> list[dict]:
    rows = read_sheet(sheet_id, "A:H", max_row)
    jobs: list[dict] = []
    for index, row in enumerate(rows, 1):
        available = cell_value(row.get("H", {})).strip()
        token = cell_image_token(row.get(image_col, {}))
        if index == 1:
            continue  # 表头
        if not token:
            continue
        name = cell_image_name(row.get(image_col, {}))
        suffix = os.path.splitext(name)[1] if name else ""
        if not suffix:
            suffix = ".jpg"  # 默认
        filename = f"{prefix}{index:03d}{suffix}"
        jobs.append(
            {
                "row": index,
                "token": token,
                "available": available,
                "filename": filename,
                "target": target_dir / filename,
            }
        )
    return jobs


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--only-available", action="store_true",
                        help="只下载 H 列标注可用的素材")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    cloth_jobs = collect(SHEET_CLOTH, "F", "cloth_row", CLOTH_DIR, 228)
    char_jobs = collect(SHEET_CHAR, "E", "char_row", CHAR_DIR, 212)
    print(f"服装素材: {len(cloth_jobs)} 行有图片")
    print(f"角色素材: {len(char_jobs)} 行有图片")

    if args.only_available:
        cloth_jobs = [j for j in cloth_jobs if "可用" in j["available"]]
        char_jobs = [j for j in char_jobs if "可用" in j["available"]]
        print(f"筛选可用后: 服装 {len(cloth_jobs)}, 角色 {len(char_jobs)}")

    if args.dry_run:
        for job in cloth_jobs[:10]:
            print(f"  cloth: row{job['row']:03d} {job['token']} -> {job['filename']} [{job['available']}]")
        for job in char_jobs[:10]:
            print(f"  char:  row{job['row']:03d} {job['token']} -> {job['filename']} [{job['available']}]")
        return 0

    all_jobs = cloth_jobs + char_jobs
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(download_image, j["token"], j["target"]): j for j in all_jobs}
        done = 0
        for future in as_completed(futures):
            job = futures[future]
            done += 1
            try:
                status = future.result()
                print(f"[{done}/{len(all_jobs)}] {job['filename']}: {status}")
            except Exception as exc:  # noqa: BLE001
                status = f"失败: {exc}"
                print(f"[{done}/{len(all_jobs)}] {job['filename']}: {status}")
            results.append({**job, "status": status})

    # 写清单 CSV
    import csv
    fieldnames = ["sheet", "row", "token", "available", "filename", "target", "status"]
    with MANIFEST.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        for job in results:
            writer.writerow({
                "sheet": "cloth" if job["filename"].startswith("cloth") else "char",
                "row": job["row"],
                "token": job["token"],
                "available": job["available"],
                "filename": job["filename"],
                "target": str(job["target"]),
                "status": job["status"],
            })
    print(f"\n清单已写入: {MANIFEST}")
    print(f"完成: 服装 {sum(1 for r in results if r['filename'].startswith('cloth') and '失败' not in r['status'])} / {len(cloth_jobs)}, "
          f"角色 {sum(1 for r in results if r['filename'].startswith('char') and '失败' not in r['status'])} / {len(char_jobs)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
