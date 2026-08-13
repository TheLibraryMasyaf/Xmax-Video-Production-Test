#!/usr/bin/env python3
"""把本地舞蹈效果 Dashboard 发布为单个、可播放媒体的飞书云文档。"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent.parent
DASHBOARD_DIR = ROOT / "舞蹈效果Dashboard"
HTML_PATH = DASHBOARD_DIR / "index.html"
PROGRESS_PATH = DASHBOARD_DIR / "feishu_doc_upload_progress.json"
FOLDER_TOKEN = "XAnWfDUC3lb4Mzd2ZzpcWyesn3e"
TITLE = "舞蹈效果评测 Dashboard"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="只校验数据和素材")
    parser.add_argument(
        "--verify",
        action="store_true",
        help="读取已上传文档并核对图片、MP4媒体块和案例数量",
    )
    parser.add_argument(
        "--max-cases",
        type=int,
        default=0,
        help="本次最多上传多少个案例；0 表示全部，用于分阶段验证",
    )
    return parser.parse_args()


def cli_path() -> str:
    found = shutil.which("lark-cli")
    if not found:
        raise RuntimeError("找不到 lark-cli")
    return found


def run_cli(args: list[str]) -> dict[str, Any]:
    env = os.environ.copy()
    env["LARKSUITE_CLI_NO_UPDATE_NOTIFIER"] = "1"
    env["LARKSUITE_CLI_NO_SKILLS_NOTIFIER"] = "1"
    completed = subprocess.run(
        [cli_path(), *args, "--as", "user"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    if completed.returncode:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise RuntimeError(f"lark-cli 调用失败（{completed.returncode}）：{detail}")
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"无法解析 lark-cli 输出：{completed.stdout[:1000]}") from exc
    if not payload.get("ok"):
        raise RuntimeError(json.dumps(payload, ensure_ascii=False))
    return payload


def load_dashboard() -> dict[str, Any]:
    content = HTML_PATH.read_text(encoding="utf-8")
    match = re.search(r"const DATA = (.*?);\n", content)
    if not match:
        raise RuntimeError("无法从 Dashboard HTML 提取 DATA")
    return json.loads(match.group(1))


def esc(value: Any) -> str:
    return html.escape(str(value), quote=False)


def table(headers: list[str], rows: list[list[Any]]) -> str:
    head = "".join(f"<th background-color=\"light-gray\">{esc(item)}</th>" for item in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{esc(item)}</td>" for item in row) + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def initial_content(data: dict[str, Any]) -> str:
    scopes = data["scopes"]
    dist_rows = []
    for name in ("总览", "手势舞", "舞蹈（全身）"):
        scope = scopes[name]
        dist = scope["distribution"]
        dist_rows.append(
            [name, scope["total"], dist["优秀"], dist["良好"], dist["合格"], dist["不合格"]]
        )

    overview = scopes["总览"]
    issue_rows = [
        [issue, count]
        for issue, count in overview["imageIssueReasons"].items()
    ]
    cause_order = list(data["causeColors"])
    cross_rows = []
    for issue, counts in overview["imageIssueCross"].items():
        cross_rows.append([issue, *[counts.get(cause, 0) for cause in cause_order]])

    grade_dist = overview["imageIssueGrades"]
    source_url = "https://zcn0qf3aul03.feishu.cn/sheets/RXdVsz4HThF9yYtW1r5cZKoAnUe"
    return "".join(
        [
            f"<title>{esc(TITLE)}</title>",
            "<p>本文件由本地交互式 Dashboard 转换为飞书原生文档。统计内容采用图表与表格呈现；案例图片与视频均作为飞书文档媒体插入，可在飞书内直接查看或播放。</p>",
            f"<p><b>数据源：</b><a href=\"{source_url}\">飞书「舞蹈效果测试结果」</a>　<b>工作表版本：</b>{esc(data['revision'])}　<b>Dashboard 更新：</b>{esc(data['updated'])}</p>",
            "<h1>效果四档分布</h1>",
            table(["范围", "样本量", "优秀", "良好", "合格", "不合格"], dist_rows),
            "<h1>图形生成质量问题专项</h1>",
            f"<p>共涉及 <b>{esc(overview['imageIssueCount'])}</b> 条视频。档位分布：优秀 {esc(grade_dist['优秀'])}、良好 {esc(grade_dist['良好'])}、合格 {esc(grade_dist['合格'])}、不合格 {esc(grade_dist['不合格'])}。</p>",
            table(["问题现象", "视频数"], issue_rows),
            "<h2>问题现象 × 唯一主归因</h2>",
            table(["问题现象", *cause_order], cross_rows),
            "<p>同一问题现象仅统计其对应的主要归因；案例区与上表使用同一归因结果，不再把一行中的所有现象和所有条件自动交叉组合。</p>",
            "<h1>图形质量案例演示</h1>",
            "<p>以下按问题现象和主要归因逐项展开。每个案例依次包含 Reference 图片、Prompt 视频、生成结果视频和 Reference 原视频。</p>",
        ]
    )


def load_progress() -> dict[str, Any]:
    if not PROGRESS_PATH.is_file():
        return {"completed_steps": []}
    return json.loads(PROGRESS_PATH.read_text(encoding="utf-8"))


def save_progress(progress: dict[str, Any]) -> None:
    temporary = PROGRESS_PATH.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(progress, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(PROGRESS_PATH)


def complete_step(progress: dict[str, Any], step: str) -> None:
    if step not in progress["completed_steps"]:
        progress["completed_steps"].append(step)
        save_progress(progress)


def append_xml(doc_id: str, content: str) -> None:
    run_cli(
        [
            "docs",
            "+update",
            "--doc",
            doc_id,
            "--command",
            "append",
            "--content",
            content,
        ]
    )


def insert_media(doc_id: str, relative_path: str, media_type: str, caption: str) -> None:
    path = DASHBOARD_DIR / relative_path
    args = [
        "docs",
        "+media-insert",
        "--doc",
        doc_id,
        "--file",
        path.relative_to(ROOT).as_posix(),
        "--type",
        media_type,
    ]
    if media_type == "image":
        args += ["--align", "center", "--width", "720", "--caption", caption]
    else:
        args += ["--file-view", "preview"]
    run_cli(args)


def validate(data: dict[str, Any]) -> tuple[int, int]:
    cases = [item for items in data["examples"].values() for item in items]
    paths = [
        DASHBOARD_DIR / path
        for item in cases
        for path in item["media"].values()
    ]
    missing = [path for path in paths if not path.is_file()]
    if missing:
        raise RuntimeError("缺少案例素材：\n" + "\n".join(str(path) for path in missing))
    return len(cases), sum(path.stat().st_size for path in paths)


def verify_remote(progress: dict[str, Any], expected_cases: int) -> None:
    payload = run_cli(
        [
            "docs",
            "+fetch",
            "--doc",
            progress["doc_id"],
            "--detail",
            "simple",
        ]
    )
    content = payload["data"]["document"]["content"]
    image_count = len(re.findall(r"<img\b", content))
    video_count = len(re.findall(r'mime="video/mp4"', content))
    preview_count = len(
        re.findall(
            r'<figure\b[^>]*view-type="Preview"[^>]*>\s*<source\b[^>]*mime="video/mp4"',
            content,
        )
    )
    source_links = len(re.findall(r">打开原表格对应行</a>", content))
    expected_videos = expected_cases * 3
    if (
        image_count < expected_cases
        or video_count != expected_videos
        or preview_count != expected_videos
        or source_links != expected_cases
    ):
        raise RuntimeError(
            "远端文档媒体数量不一致："
            f"图片 {image_count}/至少 {expected_cases}，"
            f"MP4 {video_count}/{expected_videos}，"
            f"Preview {preview_count}/{expected_videos}，"
            f"案例链接 {source_links}/{expected_cases}"
        )
    print(
        f"远端校验通过：{source_links} 个案例、{image_count} 张图片、"
        f"{preview_count} 个 Preview MP4 媒体块",
        flush=True,
    )


def main() -> int:
    args = parse_args()
    data = load_dashboard()
    case_count, media_bytes = validate(data)
    print(
        f"已校验：{case_count} 个案例，{case_count * 4} 个媒体块，"
        f"{media_bytes / 1024 / 1024:.1f} MB",
        flush=True,
    )
    if args.dry_run:
        return 0

    progress = load_progress()
    if progress.get("complete"):
        if args.verify:
            verify_remote(progress, case_count)
        print(f"文档已完成：{progress['doc_url']}", flush=True)
        return 0

    if not progress.get("doc_id"):
        payload = run_cli(
            [
                "docs",
                "+create",
                "--parent-token",
                FOLDER_TOKEN,
                "--content",
                initial_content(data),
            ]
        )
        document = payload["data"]["document"]
        progress.update(
            {
                "doc_id": document["document_id"],
                "doc_url": document["url"],
                "folder_token": FOLDER_TOKEN,
                "dashboard_revision": data["revision"],
            }
        )
        save_progress(progress)
        print(f"已创建飞书文档：{progress['doc_url']}", flush=True)

    doc_id = progress["doc_id"]
    uploaded_cases = 0
    media_specs = (
        ("reference", "Reference 图片", "image"),
        ("prompt", "Prompt 视频", "file"),
        ("result", "生成结果视频", "file"),
        ("referenceVideo", "Reference 原视频", "file"),
    )
    for issue, items in data["examples"].items():
        issue_step = f"issue:{issue}:heading"
        if issue_step not in progress["completed_steps"]:
            append_xml(doc_id, f"<h1>{esc(issue)}</h1>")
            complete_step(progress, issue_step)

        for item_number, item in enumerate(items, start=1):
            if args.max_cases and uploaded_cases >= args.max_cases:
                print("已达到本次案例上限，可再次运行继续上传。", flush=True)
                return 0
            case_id = f"{issue}:{item['cause']}:{item['sheet']}:{item['row']}"
            text_step = f"case:{case_id}:text"
            if text_step not in progress["completed_steps"]:
                case_xml = "".join(
                    [
                        f"<h2>{esc(item_number)}. {esc(item['cause'])}</h2>",
                        f"<p><b>来源：</b>{esc(item['sheet'])} 第 {esc(item['row'])} 行　<b>效果：</b>{esc(item['grade'])}</p>",
                        f"<p><b>问题描述：</b>{esc(item['problem'])}</p>",
                        f"<p><b>归因说明：</b>{esc(item['causeDescription'])}</p>",
                        f"<p><a href=\"{item['sourceLink']}\">打开原表格对应行</a></p>",
                    ]
                )
                append_xml(doc_id, case_xml)
                complete_step(progress, text_step)

            for media_key, label, media_type in media_specs:
                label_step = f"case:{case_id}:{media_key}:label"
                if label_step not in progress["completed_steps"]:
                    append_xml(doc_id, f"<p><b>{esc(label)}</b></p>")
                    complete_step(progress, label_step)
                media_step = f"case:{case_id}:{media_key}:media"
                if media_step not in progress["completed_steps"]:
                    insert_media(
                        doc_id,
                        item["media"][media_key],
                        media_type,
                        f"{issue}｜{item['cause']}｜{label}",
                    )
                    complete_step(progress, media_step)
                    print(
                        f"[{len(progress['completed_steps'])}] 已插入："
                        f"{issue} / {item['cause']} / {label}",
                        flush=True,
                    )

            end_step = f"case:{case_id}:end"
            if end_step not in progress["completed_steps"]:
                append_xml(doc_id, "<hr/>")
                complete_step(progress, end_step)
            uploaded_cases += 1

    progress["complete"] = True
    save_progress(progress)
    print(f"上传完成：{progress['doc_url']}", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr, flush=True)
        raise SystemExit(1)
