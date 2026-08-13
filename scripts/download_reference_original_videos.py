#!/usr/bin/env python3
"""按 reference 图片编号下载对应的原视频。"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


WORKSPACE = Path(__file__).resolve().parent.parent.parent
REFERENCE_DIR = WORKSPACE / "reference素材图片"
MAPPING_CSV = REFERENCE_DIR / "图片编号映射.csv"
SOURCE_CSVS = (
    REFERENCE_DIR / "参考素材列表-1.csv",
    REFERENCE_DIR / "参考素材列表-2.csv",
)
OUTPUT_DIR = REFERENCE_DIR / "reference原视频"
MANIFEST_CSV = OUTPUT_DIR / "下载清单.csv"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) reference-video-downloader/1.0"


class DownloadError(RuntimeError):
    """映射或下载失败。"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4, help="并发下载数（默认 4）")
    parser.add_argument("--retries", type=int, default=3, help="每个文件重试次数（默认 3）")
    parser.add_argument(
        "--only",
        nargs="*",
        default=[],
        help="只下载指定 reference 编号或文件名，如 8 18 reference_039.jpg",
    )
    return parser.parse_args()


def normalized_cover_name(url: str) -> str:
    path = urllib.parse.urlsplit(url).path
    return Path(urllib.parse.unquote(path)).name


def load_source_index() -> dict[str, str]:
    index: dict[str, str] = {}
    conflicts: list[str] = []
    for csv_path in SOURCE_CSVS:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                cover_url = (row.get("smart_cover_url") or "").strip()
                video_url = (row.get("original_video_url") or "").strip()
                if not cover_url or not video_url:
                    continue
                cover_name = normalized_cover_name(cover_url)
                previous = index.get(cover_name)
                if previous and previous != video_url:
                    conflicts.append(cover_name)
                else:
                    index[cover_name] = video_url
    if conflicts:
        names = ", ".join(sorted(set(conflicts))[:10])
        raise DownloadError(f"同一 smart cover 对应多个原视频 URL：{names}")
    return index


def normalize_only(values: list[str]) -> set[str]:
    selected: set[str] = set()
    for value in values:
        stem = Path(value).stem
        if stem.startswith("reference_"):
            suffix = stem.removeprefix("reference_")
        else:
            suffix = stem
        try:
            number = int(suffix)
        except ValueError as exc:
            raise DownloadError(f"无法识别 --only 值：{value}") from exc
        selected.add(f"reference_{number:03d}")
    return selected


def build_jobs(selected: set[str]) -> list[dict[str, str]]:
    source_index = load_source_index()
    jobs: list[dict[str, str]] = []
    missing: list[str] = []
    with MAPPING_CSV.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            reference_stem = Path(row["新文件名"]).stem
            if selected and reference_stem not in selected:
                continue
            original_image = row["原文件名"].strip()
            video_url = source_index.get(original_image)
            if not video_url:
                missing.append(f"{row['新文件名']} <- {original_image}")
                continue
            jobs.append(
                {
                    "reference_file": row["新文件名"].strip(),
                    "source_image_file": original_image,
                    "video_url": video_url,
                    "video_file": f"{reference_stem}.mp4",
                }
            )
    if missing:
        preview = "\n".join(f"  - {item}" for item in missing[:15])
        raise DownloadError(f"有 {len(missing)} 张图片找不到原视频映射：\n{preview}")
    if selected and len(jobs) != len(selected):
        found = {Path(job["reference_file"]).stem for job in jobs}
        absent = ", ".join(sorted(selected - found))
        raise DownloadError(f"--only 中有编号不在图片映射表：{absent}")
    if not jobs:
        raise DownloadError("没有可下载的原视频")
    return jobs


def is_mp4(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size < 12:
        return False
    with path.open("rb") as handle:
        header = handle.read(64)
    return b"ftyp" in header


def download_one(job: dict[str, str], retries: int) -> dict[str, str | int]:
    destination = OUTPUT_DIR / job["video_file"]
    if is_mp4(destination):
        return {**job, "bytes": destination.stat().st_size, "status": "existing"}

    temporary = destination.with_suffix(destination.suffix + ".part")
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(
                job["video_url"],
                headers={"User-Agent": USER_AGENT},
            )
            with urllib.request.urlopen(request, timeout=90) as response:
                with temporary.open("wb") as handle:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        handle.write(chunk)
            if not is_mp4(temporary):
                raise DownloadError("响应不是有效 MP4")
            os.replace(temporary, destination)
            return {**job, "bytes": destination.stat().st_size, "status": "downloaded"}
        except (OSError, urllib.error.URLError, DownloadError) as exc:
            if temporary.exists():
                temporary.unlink()
            if attempt == retries:
                return {
                    **job,
                    "bytes": 0,
                    "status": "failed",
                    "error": str(exc),
                }
            time.sleep(attempt * 2)
    raise AssertionError("unreachable")


def write_manifest(results: list[dict[str, str | int]]) -> None:
    fieldnames = [
        "reference_file",
        "source_image_file",
        "video_file",
        "video_url",
        "bytes",
        "status",
        "error",
    ]
    temporary = MANIFEST_CSV.with_suffix(".csv.tmp")
    with temporary.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(sorted(results, key=lambda item: str(item["reference_file"])))
    os.replace(temporary, MANIFEST_CSV)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    args = parse_args()
    if args.workers < 1 or args.retries < 1:
        raise DownloadError("--workers 和 --retries 必须大于 0")

    selected = normalize_only(args.only)
    jobs = build_jobs(selected)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"映射校验通过：{len(jobs)} 个 reference 原视频")

    results: list[dict[str, str | int]] = []
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {
            executor.submit(download_one, job, args.retries): job for job in jobs
        }
        for index, future in enumerate(as_completed(futures), start=1):
            result = future.result()
            results.append(result)
            print(
                f"[{index}/{len(jobs)}] {result['video_file']} "
                f"{result['status']} ({int(result['bytes']) / 1024 / 1024:.1f} MB)",
                flush=True,
            )

    write_manifest(results)
    failed = [result for result in results if result["status"] == "failed"]
    if failed:
        print(f"有 {len(failed)} 个下载失败，详见：{MANIFEST_CSV}", file=sys.stderr)
        return 1
    print(f"全部完成：{OUTPUT_DIR}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except DownloadError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        raise SystemExit(1)
