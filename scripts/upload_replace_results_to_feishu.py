#!/usr/bin/env python3
"""将替换测试（更换服装/更换角色）生成结果上传到飞书“更换服装/更换角色”sheet。

列结构（与目标表表头一致）：
  A = feed视频（reference 原视频，附件）
  B = prompt素材（单元格内图片）
  C = 文字prompt
  D/E/F = 效果 / 问题描述 / 归因解法（评测列，本脚本不写）
  G = 视频生成结果（附件）

数据来源：测试结果/test4/results.csv（runner 生成）+ test_plan.json。
"""

from __future__ import annotations

import argparse
import csv
import json
import mimetypes
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


WORKSPACE = Path(__file__).resolve().parent.parent.parent
SPREADSHEET_TOKEN = "RXdVsz4HThF9yYtW1r5cZKoAnUe"
DEFAULT_URL = (
    f"https://zcn0qf3aul03.feishu.cn/sheets/{SPREADSHEET_TOKEN}?sheet=NytuXZ"
)
SHEET_BY_PLAY = {
    "更换服装": {
        "sheet_id": "NytuXZ",
        "image_dir": "prompt素材图片-服装",
        "url": f"https://zcn0qf3aul03.feishu.cn/sheets/{SPREADSHEET_TOKEN}?sheet=NytuXZ",
    },
    "更换角色": {
        "sheet_id": "Yk3ZuA",
        "image_dir": "prompt素材图片-人物",
        "url": f"https://zcn0qf3aul03.feishu.cn/sheets/{SPREADSHEET_TOKEN}?sheet=Yk3ZuA",
    },
}
REFERENCE_VIDEO_DIR = "reference素材图片/reference原视频"
RESULT_DIR = "测试结果/test4"
OPERATED_COLUMNS = ("A", "B", "C", "G")
READ_COLUMNS = (*OPERATED_COLUMNS,)
MAX_SIMPLE_UPLOAD_BYTES = 20 * 1024 * 1024
UPLOAD_INTERVAL_SECONDS = 0.25


class UploadError(RuntimeError):
    """上传或校验失败。"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--test-dir",
        type=Path,
        default=Path(RESULT_DIR),
        help="包含 results.csv 与生成视频的测试目录（默认：测试结果/test4）",
    )
    parser.add_argument(
        "--play",
        choices=tuple(SHEET_BY_PLAY),
        default=None,
        help="只上传某类玩法（更换服装/更换角色）；缺省为全部",
    )
    parser.add_argument(
        "--url",
        default=None,
        help="目标飞书工作簿 URL（缺省按 play 自动选择）",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="本次最多上传多少条；0 表示全部未完成记录",
    )
    parser.add_argument(
        "--start-row",
        type=int,
        default=2,
        help="每个 play 首条记录所在行号（默认：2，即表头下一行）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只检查本地文件与 CLI 参数，不上传或写表",
    )
    parser.add_argument(
        "--progress-file",
        type=Path,
        default=None,
        help="进度 JSON 路径（默认：<test-dir>/feishu_upload_progress_replace.json）",
    )
    parser.add_argument(
        "--recheck",
        action="store_true",
        help="重新回读远端已上传行的 A/B/C/G 并刷新进度，不新增上传",
    )
    return parser.parse_args()


def resolve_workspace_path(path: Path) -> Path:
    return path.resolve() if path.is_absolute() else (WORKSPACE / path).resolve()


def cli_local_path(path: Path) -> str:
    """按 lark-cli 的安全要求返回工作区内相对路径。"""
    try:
        relative = path.resolve().relative_to(WORKSPACE)
    except ValueError as exc:
        raise UploadError(f"飞书 CLI 只接受工作区内文件：{path}") from exc
    return f".{os.sep}{relative}"


def find_lark_cli() -> str:
    candidates = ["lark-cli.cmd", "lark-cli.exe", "lark-cli"]
    for candidate in candidates:
        found = shutil.which(candidate)
        if found:
            return found
    raise UploadError("未找到 lark-cli，请先确认它已安装并位于 PATH 中")


def run_cli(
    cli: str,
    args: list[str],
    *,
    expect_ok: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    command = [cli, *args]
    if dry_run and "--dry-run" not in command:
        command.append("--dry-run")
    completed = subprocess.run(
        command,
        cwd=WORKSPACE,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    stdout = completed.stdout.strip()
    stderr = completed.stderr.strip()
    if not stdout:
        detail = stderr or f"退出码 {completed.returncode}"
        raise UploadError(f"lark-cli 未返回 JSON：{detail}")
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise UploadError(
            f"无法解析 lark-cli 输出（退出码 {completed.returncode}）：\n{stdout}\n{stderr}"
        ) from exc
    if expect_ok and (completed.returncode != 0 or not payload.get("ok")):
        message = payload.get("error", {}).get("message") or stderr or stdout
        raise UploadError(f"lark-cli 调用失败：{message}")
    return payload


def load_records(test_dir: Path) -> list[dict[str, str]]:
    manifest = test_dir / "results.csv"
    if not manifest.is_file():
        raise UploadError(f"找不到结果清单：{manifest}")
    with manifest.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    required = {
        "result_file",
        "play",
        "mode",
        "video_file",
        "image_file",
        "prompt_text",
        "status",
    }
    if not rows:
        raise UploadError(f"结果清单为空：{manifest}")
    missing = required.difference(rows[0])
    if missing:
        raise UploadError(f"结果清单缺少字段：{', '.join(sorted(missing))}")
    selected = [
        row
        for row in rows
        if row["status"].strip().lower() == "success"
        and row.get("mp4_valid", "true").strip().lower() == "true"
    ]
    if not selected:
        raise UploadError("清单中没有有效成功记录")
    return selected


def validate_local_files(
    records: list[dict[str, str]],
    test_dir: Path,
    image_dir: Path,
    reference_video_dir: Path,
) -> None:
    missing: list[Path] = []
    oversized: list[Path] = []
    for row in records:
        ordinary_paths = (
            test_dir / row["result_file"],
            reference_video_dir / row["video_file"],
        )
        if row.get("image_file"):
            ordinary_paths = (*ordinary_paths, image_dir / row["image_file"])
        for path in ordinary_paths:
            if not path.is_file():
                missing.append(path)
            elif path.stat().st_size > MAX_SIMPLE_UPLOAD_BYTES:
                oversized.append(path)
    if missing:
        preview = "\n".join(f"  - {p}" for p in missing[:10])
        raise UploadError(f"有 {len(missing)} 个本地文件不存在：\n{preview}")
    if oversized:
        preview = "\n".join(
            f"  - {p} ({p.stat().st_size / 1024 / 1024:.1f} MB)"
            for p in oversized[:10]
        )
        raise UploadError(
            "以下文件超过素材单次上传 20 MB 上限：\n" + preview
        )


def record_upload_paths(
    record: dict[str, str],
    test_dir: Path,
    reference_video_dir: Path,
    image_dir: Path,
) -> list[Path]:
    """返回该记录需要上传的本地文件路径（G/A/B）。"""
    paths = [
        test_dir / record["result_file"],
        reference_video_dir / record["video_file"],
    ]
    if record.get("image_file"):
        paths.append(image_dir / record["image_file"])
    return paths


def oversized_paths(
    record: dict[str, str],
    test_dir: Path,
    reference_video_dir: Path,
    image_dir: Path,
) -> list[Path]:
    """返回该记录中超过 20 MB 单次上传上限的文件。"""
    return [
        p
        for p in record_upload_paths(record, test_dir, reference_video_dir, image_dir)
        if p.is_file() and p.stat().st_size > MAX_SIMPLE_UPLOAD_BYTES
    ]


def is_oversized_record(
    record: dict[str, str],
    test_dir: Path,
    reference_video_dir: Path,
    image_dir: Path,
) -> bool:
    """整条记录是否因任一文件超过 20 MB 而需要走分片上传。"""
    return bool(
        oversized_paths(record, test_dir, reference_video_dir, image_dir)
    )


def read_operated_cells(
    cli: str,
    url: str,
    sheet_id: str,
    end_row: int = 500,
) -> dict[int, dict[str, dict[str, Any]]]:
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
    if data.get("has_more"):
        raise UploadError("读取 A:G 时返回 has_more=true，请增大读取范围或处理分页")
    ranges = data.get("ranges") or []
    if len(ranges) != 1:
        raise UploadError("读取 A:G 未返回唯一范围")
    item = ranges[0]
    rows = item.get("row_indices") or []
    cols = item.get("col_indices") or []
    cells = item.get("cells") or []
    result: dict[int, dict[str, dict[str, Any]]] = {}
    for row_number, row_cells in zip(rows, cells, strict=True):
        result[int(row_number)] = {
            col: cell
            for col, cell in zip(cols, row_cells, strict=True)
            if col in READ_COLUMNS
        }
    return result


def cell_has_content(cell: dict[str, Any] | None) -> bool:
    if not cell:
        return False
    if cell.get("rich_text"):
        return True
    value = cell.get("value")
    return value is not None and str(value) != ""


def upload_media(
    cli: str,
    local_path: Path,
    *,
    dry_run: bool = False,
) -> str:
    size = local_path.stat().st_size
    if size > MAX_SIMPLE_UPLOAD_BYTES:
        raise UploadError(f"文件超过 20 MB，不能单次上传：{local_path}")
    form = {
        "file_name": local_path.name,
        "parent_type": "sheet_file",
        "parent_node": SPREADSHEET_TOKEN,
        "size": size,
        "extra": json.dumps(
            {"drive_route_token": SPREADSHEET_TOKEN},
            ensure_ascii=False,
            separators=(",", ":"),
        ),
    }
    payload = run_cli(
        cli,
        [
            "api",
            "POST",
            "/open-apis/drive/v1/medias/upload_all",
            "--data",
            json.dumps(form, ensure_ascii=False, separators=(",", ":")),
            "--file",
            f"file={cli_local_path(local_path)}",
            "--as",
            "user",
        ],
        dry_run=dry_run,
    )
    if dry_run:
        return "<dry-run-file-token>"
    data = payload.get("data") or {}
    token = data.get("file_token") or data.get("fileToken")
    if not token:
        raise UploadError(f"素材上传成功但响应中没有 file_token：{payload}")
    time.sleep(UPLOAD_INTERVAL_SECONDS)
    return str(token)


def attachment_rich_text(path: Path, token: str) -> list[dict[str, Any]]:
    mime_type = mimetypes.guess_type(path.name)[0] or "video/mp4"
    return [
        {
            "type": "attachment",
            "text": path.name,
            "attachment_token": token,
            "mime_type": mime_type,
            "file_size": path.stat().st_size,
        }
    ]


def set_row_cells_with_tokens(
    cli: str,
    url: str,
    sheet_id: str,
    row_number: int,
    record: dict[str, str],
    result_path: Path,
    result_token: str,
    reference_token: str,
    *,
    dry_run: bool = False,
) -> None:
    reference_path = WORKSPACE / REFERENCE_VIDEO_DIR / record["video_file"]
    cells = [
        [
            {
                "rich_text": attachment_rich_text(reference_path, reference_token),
            },
            {},
            {"value": record["prompt_text"]},
            {},
            {},
            {},
            {"rich_text": attachment_rich_text(result_path, result_token)},
        ]
    ]
    run_cli(
        cli,
        [
            "sheets",
            "+cells-set",
            "--url",
            url,
            "--sheet-id",
            sheet_id,
            "--range",
            f"A{row_number}:G{row_number}",
            "--cells",
            json.dumps(cells, ensure_ascii=False, separators=(",", ":")),
            "--as",
            "user",
        ],
        dry_run=dry_run,
    )


def set_image_cell(
    cli: str,
    url: str,
    sheet_id: str,
    row_number: int,
    image_path: Path,
    *,
    dry_run: bool = False,
) -> None:
    run_cli(
        cli,
        [
            "sheets",
            "+cells-set-image",
            "--url",
            url,
            "--sheet-id",
            sheet_id,
            "--range",
            f"B{row_number}",
            "--image",
            cli_local_path(image_path),
            "--as",
            "user",
        ],
        dry_run=dry_run,
    )
    if not dry_run:
        time.sleep(UPLOAD_INTERVAL_SECONDS)


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {
            "version": 1,
            "completed": {},
            "assigned_rows": {},
            "media_cache": {},
        }
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UploadError(f"无法读取进度文件：{path}") from exc
    state.setdefault("completed", {})
    state.setdefault("assigned_rows", {})
    state.setdefault("media_cache", {})
    return state


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def row_complete(cells: dict[str, dict[str, Any]]) -> bool:
    """A/B/C/G 四列都有内容视为完整。"""
    return all(cell_has_content(cells.get(col)) for col in OPERATED_COLUMNS)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    args = parse_args()
    if args.limit < 0:
        raise UploadError("--limit 不能为负数")

    cli = find_lark_cli()
    test_dir = resolve_workspace_path(args.test_dir)
    reference_video_dir = WORKSPACE / REFERENCE_VIDEO_DIR
    records = load_records(test_dir)
    if args.play:
        records = [r for r in records if r["play"] == args.play]
    if not records:
        raise UploadError("没有符合条件的记录")
    progress_file = resolve_workspace_path(
        args.progress_file or (test_dir / "feishu_upload_progress_replace.json")
    )

    # 按 play 分组并校验本地文件
    by_play: dict[str, list[dict[str, str]]] = {}
    for record in records:
        play = record["play"]
        if play not in SHEET_BY_PLAY:
            raise UploadError(f"未知玩法：{play}")
        by_play.setdefault(play, []).append(record)

    state = load_state(progress_file)
    oversized = state.setdefault("oversized", {})
    completed = state["completed"]
    for play, group in by_play.items():
        config = SHEET_BY_PLAY[play]
        image_dir = WORKSPACE / config["image_dir"]
        # 先记录超限文件到进度文件 oversized，再将其从本轮上传中剔除
        for record in group:
            if record["result_file"] in oversized:
                continue
            if record["result_file"] in completed:
                # 已通过分片上传完成，不再重新标记
                continue
            big = oversized_paths(record, test_dir, reference_video_dir, image_dir)
            if big:
                oversized[record["result_file"]] = {
                    "play": play,
                    "row": None,
                    "oversized_files": [str(p) for p in big],
                    "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                }
        group[:] = [
            r
            for r in group
            if not is_oversized_record(r, test_dir, reference_video_dir, image_dir)
        ]
        validate_local_files(
            group,
            test_dir,
            image_dir,
            reference_video_dir,
        )
    if oversized:
        save_state(progress_file, state)

    completed = state["completed"]
    assigned = state["assigned_rows"]
    media_cache = state["media_cache"]

    for play, group in by_play.items():
        config = SHEET_BY_PLAY[play]
        sheet_id = config["sheet_id"]
        url = args.url or config["url"]
        print(
            json.dumps(
                {
                    "play": play,
                    "sheet_id": sheet_id,
                    "records": len(group),
                    "already_completed": sum(
                        1 for r in group if r["result_file"] in completed
                    ),
                },
                ensure_ascii=False,
            )
        )

        if args.recheck:
            remote_rows = read_operated_cells(cli, url, sheet_id)
            refreshed = 0
            for record in group:
                row_number = assigned.get(record["result_file"])
                if not row_number:
                    continue
                cells = remote_rows.get(int(row_number)) or {}
                if row_complete(cells):
                    completed[record["result_file"]] = {
                        "row": int(row_number),
                        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    }
                    refreshed += 1
            save_state(progress_file, state)
            print(
                json.dumps(
                    {"play": play, "recheck_completed": refreshed},
                    ensure_ascii=False,
                )
            )
            continue

        pending = [r for r in group if r["result_file"] not in completed]
        if args.limit:
            pending = pending[: args.limit]
        print(
            json.dumps(
                {"play": play, "this_run": len(pending)},
                ensure_ascii=False,
            )
        )
        if args.dry_run:
            continue

        # 行号：每个 play 从 start_row 开始顺序分配；复用进度中已有 assigned 行
        used_rows = {
            int(v)
            for k, v in assigned.items()
            if v is not None
        }
        next_row = args.start_row
        while next_row in used_rows:
            next_row += 1
        for record in pending:
            result_file = record["result_file"]
            result_path = test_dir / result_file
            reference_path = reference_video_dir / record["video_file"]
            image_path = (
                WORKSPACE / config["image_dir"] / record["image_file"]
                if record.get("image_file")
                else None
            )
            try:
                # 1) 上传结果视频
                result_token = upload_media(cli, result_path)
                # 2) 上传 reference 视频
                reference_token = upload_media(cli, reference_path)
                # 3) 写 A/C/G
                set_row_cells_with_tokens(
                    cli,
                    url,
                    sheet_id,
                    next_row,
                    record,
                    result_path,
                    result_token,
                    reference_token,
                )
                # 4) 写 B 列图片（单元格嵌入）
                if image_path:
                    set_image_cell(cli, url, sheet_id, next_row, image_path)
                completed[result_file] = {
                    "row": next_row,
                    "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                }
                assigned[result_file] = next_row
                save_state(progress_file, state)
                print(
                    json.dumps(
                        {
                            "uploaded": result_file,
                            "play": play,
                            "row": next_row,
                        },
                        ensure_ascii=False,
                    )
                )
                next_row += 1
            except UploadError as exc:
                print(
                    json.dumps(
                        {
                            "upload_failed": result_file,
                            "play": play,
                            "row": next_row,
                            "error": str(exc),
                        },
                        ensure_ascii=False,
                    ),
                    file=sys.stderr,
                )
                raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
