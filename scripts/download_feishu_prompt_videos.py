#!/usr/bin/env python3
"""通过已登录的 lark-cli 下载指定飞书表格 F 列的视频附件。"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
URL = "https://zcn0qf3aul03.feishu.cn/sheets/L87iseboVhX3Ldt2FeLctQvSnVy"
TARGETS = {
    "手势舞": ROOT / "prompt素材视频-手势舞",
    "舞蹈（全身）": ROOT / "prompt素材视频-舞蹈（全身）",
}
BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def cli_path() -> str:
    for name in ("lark-cli", "lark-cli.cmd", "lark-cli.exe"):
        path = shutil.which(name)
        if path:
            return path
    raise RuntimeError("找不到 lark-cli")


def cli_json(cli: str, args: list[str]) -> dict:
    proc = subprocess.run(
        [cli, *args, "--as", "user"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
    result = json.loads(proc.stdout)
    if not result.get("ok"):
        raise RuntimeError(json.dumps(result, ensure_ascii=False))
    return result


def clean_name(name: str, row: int) -> str:
    name = BAD_NAME.sub("_", name).strip().strip(".")
    if not name:
        name = f"row{row:03d}.mp4"
    if not Path(name).suffix:
        name += ".mp4"
    return name[:220]


def get_videos(
    cli: str, url: str, sheet_name: str, sheet_id: str, row_count: int
) -> list[dict]:
    result = cli_json(
        cli,
        [
            "sheets",
            "+cells-get",
            "--url",
            url,
            "--sheet-id",
            sheet_id,
            "--range",
            f"F1:F{row_count}",
            "--include",
            "value",
            "--max-chars",
            "500000",
        ],
    )
    data = result["data"]
    if data.get("has_more"):
        raise RuntimeError(f"{sheet_name} 的 F 列没有完整返回")
    videos: list[dict] = []
    for block in data.get("ranges", []):
        if block.get("truncated"):
            raise RuntimeError(f"{sheet_name} 的 F 列被截断")
        for index, row_cells in enumerate(block.get("cells", [])):
            row = int(block["row_indices"][index])
            if not row_cells:
                continue
            for rich in (row_cells[0] or {}).get("rich_text", []):
                token = rich.get("attachment_token")
                mime = str(rich.get("mime_type") or "")
                if token and mime.startswith("video/"):
                    videos.append(
                        {
                            "sheet": sheet_name,
                            "row": row,
                            "token": str(token),
                            "name": clean_name(str(rich.get("text") or ""), row),
                            "size": (
                                int(rich["file_size"])
                                if rich.get("file_size") is not None
                                else None
                            ),
                        }
                    )
    return videos


def download(cli: str, video: dict, folder: Path) -> tuple[Path, bool]:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / video["name"]
    expected = video["size"]
    if target.exists() and (expected is None or target.stat().st_size == expected):
        return target, True
    if target.exists():
        target = folder / f"F{video['row']:03d}_{video['name']}"
    partial = target.with_suffix(target.suffix + ".part")
    if partial.exists():
        partial.unlink()
    relative = partial.relative_to(ROOT)
    proc = subprocess.run(
        [
            cli,
            "api",
            "GET",
            f"/open-apis/drive/v1/medias/{video['token']}/download",
            "--as",
            "user",
            "--output",
            os.fspath(relative),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
    if not partial.exists():
        raise RuntimeError("CLI 未生成下载文件")
    if expected is not None and partial.stat().st_size != expected:
        raise RuntimeError(
            f"文件大小不符：期望 {expected}，实际 {partial.stat().st_size}"
        )
    partial.replace(target)
    return target, False


def save_report(folder: Path, videos: list[dict], failures: list[tuple[dict, str]]):
    errors = {video["token"]: reason for video, reason in failures}
    with (folder / "下载清单.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.writer(stream)
        writer.writerow(("sheet", "F列行号", "文件名", "attachment_token", "字节数", "状态"))
        for video in videos:
            writer.writerow(
                (
                    video["sheet"],
                    video["row"],
                    video["name"],
                    video["token"],
                    video["size"] or "",
                    errors.get(video["token"], "成功"),
                )
            )
    failed = folder / "下载失败.csv"
    if failures:
        with failed.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("sheet", "F列行号", "文件名", "attachment_token", "原因"))
            for video, reason in failures:
                writer.writerow(
                    (
                        video["sheet"],
                        video["row"],
                        video["name"],
                        video["token"],
                        reason,
                    )
                )
    elif failed.exists():
        failed.unlink()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=URL)
    parser.add_argument("--delay", type=float, default=0.25)
    args = parser.parse_args()
    cli = cli_path()
    info = cli_json(cli, ["sheets", "+workbook-info", "--url", args.url])
    sheets = {
        str(s.get("sheet_name") or s.get("title")): s
        for s in info["data"]["sheets"]
    }
    success = failed_count = 0
    for sheet_name, folder in TARGETS.items():
        sheet = sheets.get(sheet_name)
        if not sheet:
            raise RuntimeError(f"找不到 sheet：{sheet_name}")
        videos = get_videos(
            cli,
            args.url,
            sheet_name,
            str(sheet["sheet_id"]),
            int(sheet["row_count"]),
        )
        failures: list[tuple[dict, str]] = []
        print(f"\n[{sheet_name}] 找到 {len(videos)} 个视频")
        for number, video in enumerate(videos, 1):
            try:
                path, skipped = download(cli, video, folder)
                success += 1
                action = "已存在" if skipped else "已下载"
                print(f"  {number}/{len(videos)} {action}: {path.name}", flush=True)
            except Exception as error:
                failed_count += 1
                failures.append((video, str(error)))
                print(
                    f"  {number}/{len(videos)} 失败 F{video['row']}: {error}",
                    file=sys.stderr,
                    flush=True,
                )
            time.sleep(max(args.delay, 0))
        save_report(folder, videos, failures)
    print(f"\n完成：成功/已存在 {success}，失败 {failed_count}")
    return 1 if failed_count else 0


if __name__ == "__main__":
    raise SystemExit(main())
