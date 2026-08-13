#!/usr/bin/env python3
"""从 codex 评测结果生成替换玩法（更换服装/更换角色）Dashboard。

数据源（均为本地生成结果，无需访问飞书）：
- 测试结果/评审素材/test4_replace/codex_assess_progress.json
- 测试结果/评审素材/test4_replace/review_index.csv

输出：
- 替换效果Dashboard/index.html
- 替换效果Dashboard/统计明细.csv
- 替换效果Dashboard/assets/examples/<玩法>_<行号>/ 样例素材

样例选择约束：每个演示样例的 reference 原视频与 prompt 图片尽量互不重复。
"""

from __future__ import annotations

import csv
import json
import re
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
OUTPUT_DIR = ROOT / "替换效果Dashboard"
HTML_PATH = OUTPUT_DIR / "index.html"
DETAIL_PATH = OUTPUT_DIR / "统计明细.csv"
EXAMPLE_ASSET_DIR = OUTPUT_DIR / "assets" / "examples"

REVIEW_INDEX_PATH = ROOT / "测试结果" / "评审素材" / "test4_replace" / "review_index.csv"
PROGRESS_PATH = ROOT / "测试结果" / "评审素材" / "test4_replace" / "codex_assess_progress.json"

REFERENCE_VIDEO_DIR = ROOT / "reference素材图片" / "reference原视频"
CLOTH_PROMPT_DIR = ROOT / "prompt素材图片-服装"
CHAR_PROMPT_DIR = ROOT / "prompt素材图片-人物"
RESULT_DIR = ROOT / "测试结果" / "test4"

SPREADSHEET_TOKEN = "RXdVsz4HThF9yYtW1r5cZKoAnUe"
SHEET_BY_PLAY = {
    "更换服装": "NytuXZ",
    "更换角色": "Yk3ZuA",
}

GRADES = ("优秀", "良好", "合格", "不合格")
GRADE_COLORS = {
    "优秀": "#17b26a",
    "良好": "#84cc16",
    "合格": "#f5b942",
    "不合格": "#f04438",
}

# 现象标签：对 codex 问题描述打标签
ISSUE_RULES: tuple[tuple[str, str], ...] = (
    (
        "人物/服饰特征不一致",
        r"人物.*(?:不一致|漂移|突变|变化)|服饰.*(?:不一致|漂移|错误|未.*替换|替换.*(?:错误|不准))|"
        r"服装.*(?:不一致|漂移|错误|未.*替换|替换.*(?:错误|不准))|面部.*(?:突变|不一致)|性别.*突变|"
        r"衣服.*(?:没|未|没有).*(?:替换|遵循|保持)|特征.*失稳|身份.*失稳",
    ),
    (
        "镜头/景别漂移",
        r"景别|镜头|近景|远景|半身|全身.*(?:近景|远景)|尺度漂移|构图.*(?:漂移|变化)|取景.*(?:漂移|变化)",
    ),
    (
        "动作还原/时序问题",
        r"动作.*(?:缺失|丢失|不全|不完整|不符|错误|未还原)|腿部.*缺失|下半身.*缺失|"
        r"卡顿|掉帧|停顿|不流畅|时序.*(?:不稳|漂移|跳跃)|跨帧.*(?:不稳|漂移)",
    ),
    (
        "细节还原不足",
        r"细节.*(?:缺失|丢失|不足|错误|漂移)|袖口|领口|裙摆|头饰|蕾丝|流苏|荷叶边|花边|"
        r"配饰.*(?:缺失|漂移|错误)|装饰.*(?:缺失|漂移)",
    ),
    (
        "清晰度/画面问题",
        r"模糊|不清晰|清晰度|重影|闪烁|残影|变形|扭曲|黑屏|花屏",
    ),
)

# 归因标签：对 codex 归因/解法打标签
CAUSE_RULES: tuple[tuple[str, str], ...] = (
    (
        "Reference 取景/信息限制",
        r"reference.*(?:半身|近景|取景|遮挡|信息不足|未展示|全身|限制)|参考图.*(?:半身|近景|遮挡|信息不足|限制)",
    ),
    (
        "Prompt 特征复杂",
        r"prompt.*(?:复杂|细节多|头饰|服装结构)|头饰复杂|服饰复杂|结构复杂|特征.*复杂",
    ),
    (
        "模型约束/一致性不足",
        r"约束不足|一致性.*(?:不足|弱)|绑定不足|跨帧.*(?:一致|稳定)|身份.*(?:保持|约束)|"
        r"时序.*(?:约束|稳定|一致)|训练.*不足|模型.*(?:不足|限制|无法)|未.*稳定继承",
    ),
    (
        "多因素/其他",
        r"同时|以及|多种|综合|建议",
    ),
)

# 样例数量配置：按评级选择演示样例数
PER_ISSUE_EXAMPLES = 5

# 归因颜色（堆叠柱状图图例与分段着色用）
CAUSE_COLORS = {
    "Reference 取景/信息限制": "#06aed4",
    "Prompt 特征复杂": "#f79009",
    "模型约束/一致性不足": "#1570ef",
    "多因素/其他": "#98a2b3",
}
CAUSE_ORDER = tuple(CAUSE_COLORS)

# 样例分组（tab）顺序：按问题现象分组
EXAMPLE_GROUPS = tuple(label for label, _ in ISSUE_RULES)


def load_rows() -> list[dict[str, Any]]:
    progress = json.loads(PROGRESS_PATH.read_text(encoding="utf-8"))
    index: dict[str, dict[str, str]] = {}
    with REVIEW_INDEX_PATH.open("r", encoding="utf-8-sig", newline="") as stream:
        for rec in csv.DictReader(stream):
            index[rec["row"]] = rec
    rows: list[dict[str, Any]] = []
    for row_key, value in progress.items():
        row: dict[str, Any] = {
            "row": int(row_key),
            "sheet": value["sheet"],
            "result_file": value["result_file"],
            "grade": value.get("rating", ""),
            "problem": str(value.get("problem") or "").strip(),
            "cause": str(value.get("cause") or "").strip(),
        }
        record = index.get(row_key, {})
        row["video_file"] = record.get("video_file", "")
        row["image_file"] = record.get("image_file", "")
        row["prompt_text"] = record.get("prompt_text", "")
        row["result_duration"] = record.get("result_duration", "")
        row["batch_file"] = record.get("batch_file", "")
        rows.append(row)
    return rows


def classify(text: str, rules: tuple[tuple[str, str], ...]) -> list[str]:
    tags = [label for label, pattern in rules if re.search(pattern, text, re.I)]
    return tags


def enrich(rows: list[dict[str, Any]]) -> None:
    for row in rows:
        row["issue_tags"] = classify(row["problem"], ISSUE_RULES)
        row["cause_tags"] = classify(row["cause"], CAUSE_RULES)


def media_paths(row: dict[str, Any]) -> dict[str, Path]:
    image_file = row["image_file"]
    if image_file.startswith("char_"):
        prompt_dir = CHAR_PROMPT_DIR
    else:
        prompt_dir = CLOTH_PROMPT_DIR
    batch = Path(row["batch_file"])
    return {
        "reference": REFERENCE_VIDEO_DIR / row["video_file"],
        "prompt": prompt_dir / image_file,
        "result": RESULT_DIR / row["result_file"],
        "contact": ROOT / batch,
    }


def example_link(row: dict[str, Any]) -> str:
    sheet_id = SHEET_BY_PLAY.get(row["sheet"], "NytuXZ")
    return (
        f"https://zcn0qf3aul03.feishu.cn/sheets/{SPREADSHEET_TOKEN}"
        f"?sheet={sheet_id}&range=A{row['row']}:G{row['row']}"
    )


def prepare_examples(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """按「问题现象 × 主要归因」选择演示样例。

    每个问题现象一个 tab，组内覆盖不同主要归因（按 CAUSE_ORDER 优先取未覆盖的归因），
    同时贪心保证 reference 原视频与 prompt 图片尽量不重复。
    样例素材只保留 reference 原视频 / prompt 图片 / 视频生成结果（不复制联系图）。
    """
    examples: dict[str, list[dict[str, Any]]] = {g: [] for g in EXAMPLE_GROUPS}
    used_references: set[str] = set()
    used_prompts: set[str] = set()
    copied: dict[int, dict[str, str]] = {}

    for issue in EXAMPLE_GROUPS:
        candidates = [row for row in rows if issue in row["issue_tags"]]
        # 所有展示素材文件必须存在（仅 reference/prompt/result 三项，联系图已不展示）
        candidates = [
            row for row in candidates
            if all(path.is_file() for media_type, path in media_paths(row).items() if media_type != "contact")
        ]
        if not candidates:
            continue
        selected: list[dict[str, Any]] = []
        remaining = list(candidates)
        used_causes: set[str] = set()
        limit = PER_ISSUE_EXAMPLES
        # 优先选择 reference/prompt 都未用过、且主要归因尚未覆盖的样例
        while remaining and len(selected) < limit:
            scored: list[tuple[tuple[int, int, int, int], dict[str, Any]]] = []
            for row in remaining:
                paths = media_paths(row)
                ref_unused = str(paths["reference"]) not in used_references
                prompt_unused = str(paths["prompt"]) not in used_prompts
                main_cause = next(
                    (c for c in CAUSE_ORDER if c in row["cause_tags"]),
                    "多因素/其他",
                )
                cause_uncovered = main_cause not in used_causes
                # 归因未覆盖 > reference 未用 > prompt 未用 > 行号小优先
                score = (
                    int(cause_uncovered),
                    int(ref_unused),
                    int(prompt_unused),
                    -int(row["row"]),
                )
                scored.append((score, row))
            scored.sort(key=lambda item: item[0], reverse=True)
            best = scored[0][1]
            selected.append(best)
            remaining.remove(best)
            paths = media_paths(best)
            used_references.add(str(paths["reference"]))
            used_prompts.add(str(paths["prompt"]))
            main_cause = next(
                (c for c in CAUSE_ORDER if c in best["cause_tags"]),
                "多因素/其他",
            )
            used_causes.add(main_cause)

        for row in selected:
            row_key = row["row"]
            if row_key not in copied:
                paths = media_paths(row)
                folder_name = (
                    ("cloth" if row["sheet"] == "更换服装" else "char")
                    + f"_{row['row']:03d}"
                )
                target_dir = EXAMPLE_ASSET_DIR / folder_name
                target_dir.mkdir(parents=True, exist_ok=True)
                media_urls: dict[str, str] = {}
                # 只复制 reference / prompt / result，不复制联系图
                for media_type, source in paths.items():
                    if media_type == "contact":
                        continue
                    target = target_dir / f"{media_type}{source.suffix.lower()}"
                    shutil.copy2(source, target)
                    media_urls[media_type] = target.relative_to(OUTPUT_DIR).as_posix()
                copied[row_key] = media_urls
            main_cause = next(
                (c for c in CAUSE_ORDER if c in row["cause_tags"]),
                "多因素/其他",
            )
            examples[issue].append(
                {
                    "issue": issue,
                    "cause": main_cause,
                    "grade": row["grade"],
                    "sheet": row["sheet"],
                    "row": row["row"],
                    "problem": row["problem"],
                    "cause_text": row["cause"],
                    "prompt_text": row["prompt_text"],
                    "video_file": row["video_file"],
                    "image_file": row["image_file"],
                    "issue_tags": row["issue_tags"],
                    "cause_tags": row["cause_tags"],
                    "sourceLink": example_link(row),
                    "media": copied[row_key],
                }
            )
    return {g: items for g, items in examples.items() if items}


def build_data(rows: list[dict[str, Any]]) -> dict[str, Any]:
    scopes = {
        "总览": rows,
        "更换服装": [row for row in rows if row["sheet"] == "更换服装"],
        "更换角色": [row for row in rows if row["sheet"] == "更换角色"],
    }
    data: dict[str, Any] = {
        "updated": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M"),
        "grades": list(GRADES),
        "colors": GRADE_COLORS,
        "causeColors": CAUSE_COLORS,
        "scopes": {},
    }
    for name, items in scopes.items():
        total = len(items)
        distribution = {g: sum(1 for r in items if r["grade"] == g) for g in GRADES}
        issue_reasons: dict[str, int] = {}
        for row in items:
            for tag in row["issue_tags"]:
                issue_reasons[tag] = issue_reasons.get(tag, 0) + 1
        cause_reasons: dict[str, int] = {}
        for row in items:
            for tag in row["cause_tags"]:
                cause_reasons[tag] = cause_reasons.get(tag, 0) + 1
        # 现象 × 归因 堆叠交叉：issue -> cause -> 命中数（同一记录可命中多个，按组合计数）
        issue_cause_cross: dict[str, dict[str, int]] = {}
        for row in items:
            for issue in row["issue_tags"]:
                bucket = issue_cause_cross.setdefault(issue, {})
                for cause in row["cause_tags"]:
                    bucket[cause] = bucket.get(cause, 0) + 1
        data["scopes"][name] = {
            "total": total,
            "distribution": distribution,
            "issueReasons": issue_reasons,
            "causeReasons": cause_reasons,
            "issueCauseCross": issue_cause_cross,
            "excellentCount": distribution["优秀"],
            "failCount": distribution["不合格"],
        }
    return data


def write_detail(rows: list[dict[str, Any]]) -> None:
    with DETAIL_PATH.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            (
                "sheet",
                "行号",
                "效果",
                "问题描述",
                "归因/解法",
                "现象标签",
                "归因标签",
                "reference原视频",
                "prompt图片",
                "结果视频",
                "视频时长(秒)",
            )
        )
        for row in sorted(rows, key=lambda r: r["row"]):
            writer.writerow(
                (
                    row["sheet"],
                    row["row"],
                    row["grade"],
                    row["problem"],
                    row["cause"],
                    "；".join(row["issue_tags"]),
                    "；".join(row["cause_tags"]),
                    row["video_file"],
                    row["image_file"],
                    row["result_file"],
                    row["result_duration"],
                )
            )


def render_html(data: dict[str, Any]) -> str:
    scopes = ["总览", "更换服装", "更换角色"]
    grades = data["grades"]
    colors = data["colors"]
    payload = json.dumps(data, ensure_ascii=False)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>替换效果评测 Dashboard</title>
  <style>
    :root {{
      --bg:#f2f4f7; --panel:#fff; --ink:#182230; --muted:#667085;
      --line:#e4e7ec; --navy:#102a43; --blue:#1570ef;
      --excellent:#17b26a; --good:#84cc16; --pass:#f5b942; --fail:#f04438;
    }}
    * {{ box-sizing:border-box }}
    body {{ margin:0; background:var(--bg); color:var(--ink); font-family:Inter,"PingFang SC","Microsoft YaHei",sans-serif; }}
    .shell {{ max-width:1440px; margin:auto; padding:32px; }}
    header {{ display:flex; justify-content:space-between; align-items:flex-end; gap:24px; margin-bottom:24px; }}
    .eyebrow {{ color:var(--blue); font-size:12px; font-weight:800; letter-spacing:.14em; text-transform:uppercase; }}
    h1 {{ margin:7px 0 6px; font-size:30px; letter-spacing:-.03em; }}
    .subtitle,.meta {{ color:var(--muted); font-size:13px; }}
    .meta {{ text-align:right; line-height:1.7; }}
    .kpis {{ display:grid; grid-template-columns:repeat(4,1fr); gap:14px; margin-bottom:18px; }}
    .kpi,.panel {{ background:var(--panel); border:1px solid var(--line); border-radius:16px; box-shadow:0 1px 2px rgba(16,42,67,.04); }}
    .kpi {{ padding:18px 20px; position:relative; overflow:hidden; }}
    .kpi:before {{ content:""; position:absolute; inset:0 auto 0 0; width:4px; background:var(--accent); }}
    .kpi-label {{ color:var(--muted); font-size:12px; font-weight:700; }}
    .kpi-value {{ margin-top:8px; font-size:28px; font-weight:800; letter-spacing:-.04em; }}
    .kpi-note {{ color:var(--muted); font-size:12px; margin-top:4px; }}
    .panel {{ padding:22px; margin-bottom:18px; }}
    .panel-title {{ display:flex; align-items:flex-start; justify-content:space-between; gap:16px; margin-bottom:20px; }}
    .panel-title h2 {{ margin:0; font-size:17px; }}
    .panel-title p {{ margin:5px 0 0; color:var(--muted); font-size:12px; }}
    .dist-grid {{ display:grid; grid-template-columns:repeat(3,1fr); gap:14px; }}
    .dist-card {{ border:1px solid var(--line); border-radius:13px; padding:16px; }}
    .dist-head {{ display:flex; justify-content:space-between; font-size:13px; font-weight:750; }}
    .dist-head span:last-child {{ color:var(--muted); font-weight:600; }}
    .stack {{ display:flex; height:14px; overflow:hidden; border-radius:99px; background:#eef1f4; margin:14px 0 12px; }}
    .seg {{ min-width:0; transition:width .4s ease; }}
    .legend {{ display:grid; grid-template-columns:repeat(2,1fr); gap:8px 14px; }}
    .legend-row {{ display:flex; align-items:center; justify-content:space-between; font-size:12px; }}
    .legend-name {{ display:flex; align-items:center; gap:7px; color:var(--muted); }}
    .dot {{ width:8px; height:8px; border-radius:50%; }}
    .legend-num {{ font-weight:750; }}
    .reason-grid {{ display:grid; grid-template-columns:1fr 1fr; gap:18px; }}
    .tabs {{ display:flex; gap:4px; padding:4px; background:#f2f4f7; border-radius:10px; }}
    .tab {{ border:0; background:transparent; color:var(--muted); padding:7px 10px; border-radius:7px; cursor:pointer; font:inherit; font-size:12px; }}
    .tab.active {{ background:white; color:var(--ink); box-shadow:0 1px 3px rgba(16,24,40,.12); font-weight:700; }}
    .bars {{ display:flex; flex-direction:column; gap:14px; min-height:245px; }}
    .bar-head {{ display:flex; justify-content:space-between; gap:12px; font-size:12px; margin-bottom:6px; }}
    .bar-name {{ font-weight:650; }}
    .bar-num {{ color:var(--muted); white-space:nowrap; }}
    .track {{ height:9px; background:#eef1f4; border-radius:99px; overflow:hidden; }}
    .fill {{ height:100%; border-radius:99px; min-width:3px; }}
    .example-tabs {{ margin-bottom:18px; flex-wrap:wrap; }}
    .example-grid {{ display:grid; grid-template-columns:1fr; gap:20px; }}
    .example-card {{ border:1px solid var(--line); border-radius:14px; overflow:hidden; background:#fcfcfd; }}
    .example-copy {{ padding:16px 17px 14px; }}
    .example-top {{ display:flex; justify-content:space-between; gap:12px; align-items:flex-start; }}
    .example-copy h3 {{ margin:0; font-size:15px; }}
    .example-link {{ color:var(--blue); text-decoration:none; font-size:12px; font-weight:700; white-space:nowrap; }}
    .example-desc {{ color:var(--muted); font-size:12px; line-height:1.65; margin:8px 0 0; }}
    .tag {{ display:inline-block; margin:2px 4px 0 0; padding:2px 7px; border-radius:99px; font-size:11px; font-weight:650; background:#eef4ff; color:var(--blue); }}
    .cross-legend {{ display:flex; flex-wrap:wrap; gap:10px 18px; margin-bottom:18px; }}
    .cross-legend .legend-name {{ font-size:11px; }}
    .cross-chart {{ display:flex; flex-direction:column; gap:17px; }}
    .cross-axis {{ display:flex; justify-content:space-between; color:var(--muted); font-size:10px; margin-bottom:-9px; border-bottom:1px dashed var(--line); padding-bottom:4px; }}
    .cross-head {{ display:flex; justify-content:space-between; gap:16px; margin-bottom:7px; font-size:12px; }}
    .cross-head strong {{ font-weight:700; }}
    .cross-head span {{ color:var(--muted); }}
    .cross-stack {{ height:26px; display:flex; overflow:hidden; border-radius:7px; background:#eef1f4; }}
    .cross-seg {{ display:flex; align-items:center; justify-content:center; min-width:3px; color:#fff; font-size:10px; font-weight:800; }}
    .media-grid {{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); border-top:1px solid var(--line); }}
    .media-item {{ padding:12px; border-right:1px solid var(--line); min-width:0; }}
    .media-item:last-child {{ border-right:0; }}
    .media-label {{ display:block; color:var(--muted); font-size:11px; font-weight:700; margin-bottom:8px; }}
    .media-item img,.media-item video {{ width:100%; height:320px; display:block; object-fit:contain; background:#101828; border-radius:8px; }}
    footer {{ color:var(--muted); font-size:11px; margin-top:18px; text-align:right; }}
    @media(max-width:900px) {{
      .shell {{ padding:20px; }} header {{ align-items:flex-start; flex-direction:column; }}
      .meta {{ text-align:left; }} .kpis {{ grid-template-columns:repeat(2,1fr); }}
      .dist-grid,.reason-grid,.example-grid {{ grid-template-columns:1fr; }}
      .media-grid {{ grid-template-columns:repeat(2,minmax(0,1fr)); }}
      .media-item:nth-child(2n) {{ border-right:0; }}
      .media-item img,.media-item video {{ height:260px; }}
    }}
    @media(max-width:560px) {{
      .media-grid {{ grid-template-columns:1fr; }}
      .media-item {{ border-right:0; }}
      .media-item img,.media-item video {{ height:280px; }}
    }}
  </style>
</head>
<body>
<main class="shell">
  <header>
    <div>
      <div class="eyebrow">XMAX · REPLACE REVIEW</div>
      <h1>替换效果评测 Dashboard</h1>
      <div class="subtitle">更换服装 × 更换角色｜四档效果与问题/归因分布</div>
    </div>
    <div class="meta">数据源：codex 评测结果（400 条）<br>更新于 <span id="updated"></span></div>
  </header>

  <section class="panel">
    <div class="kpis" id="kpis"></div>
    <div class="dist-grid" id="distribution"></div>
  </section>

  <section class="panel">
    <div class="panel-title">
      <div><h2>问题现象 × 主要归因堆叠分布</h2><p>基于 codex 对每条生成视频的问题描述与归因/解法打标签；同一记录可命中多个现象与归因，按组合计数</p></div>
    </div>
    <div class="tabs" id="reason-tabs"></div>
    <div class="cross-wrap">
      <div class="cross-legend" id="cause-cross-legend"></div>
      <div class="cross-chart" id="cause-cross-chart"></div>
    </div>
  </section>

  <section class="panel">
    <div class="panel-title">
      <div><h2>问题案例演示</h2><p>按问题现象切换；每个样例的 reference 原视频与 prompt 图片尽量互不重复，组内覆盖不同主要归因</p></div>
    </div>
    <div class="tabs example-tabs" id="example-tabs"></div>
    <div class="example-grid" id="example-grid"></div>
  </section>

  <footer>Source of truth: codex 评测 · 明细见「统计明细.csv」</footer>
</main>
<script>
const DATA = {payload};
const grades = DATA.grades;
const scopes = ["总览","更换服装","更换角色"];
const pct = (n,d) => d ? (n/d*100).toFixed(1) : "0.0";
document.querySelector("#updated").textContent = DATA.updated;

const total = DATA.scopes["总览"];
const quality = total.distribution["优秀"] + total.distribution["良好"];
document.querySelector("#kpis").innerHTML = [
  ["有效样本", total.total, "更换服装 + 更换角色", "#1570ef"],
  ["优秀", total.distribution["优秀"], pct(total.distribution["优秀"],total.total)+"%", DATA.colors["优秀"]],
  ["优秀 + 良好", quality, pct(quality,total.total)+"%", DATA.colors["良好"]],
  ["不合格", total.distribution["不合格"], pct(total.distribution["不合格"],total.total)+"%", DATA.colors["不合格"]]
].map(x=>`<div class="kpi" style="--accent:${{x[3]}}"><div class="kpi-label">${{x[0]}}</div><div class="kpi-value">${{x[1]}}</div><div class="kpi-note">${{x[2]}}</div></div>`).join("");

document.querySelector("#distribution").innerHTML = scopes.map(name => {{
  const s=DATA.scopes[name];
  const stack=grades.map(g=>`<div class="seg" style="width:${{pct(s.distribution[g],s.total)}}%;background:${{DATA.colors[g]}}" title="${{g}} ${{s.distribution[g]}}"></div>`).join("");
  const legend=grades.map(g=>`<div class="legend-row"><span class="legend-name"><i class="dot" style="background:${{DATA.colors[g]}}"></i>${{g}}</span><span class="legend-num">${{s.distribution[g]}} · ${{pct(s.distribution[g],s.total)}}%</span></div>`).join("");
  return `<div class="dist-card"><div class="dist-head"><span>${{name}}</span><span>n=${{s.total}}</span></div><div class="stack">${{stack}}</div><div class="legend">${{legend}}</div></div>`;
}}).join("");

function renderCross(scope) {{
  const s=DATA.scopes[scope];
  const cross=s.issueCauseCross||{{}};
  const causeOrder=Object.keys(DATA.causeColors);
  const usedCauses=causeOrder.filter(c=>Object.values(cross).some(x=>x[c]));
  document.querySelector("#cause-cross-legend").innerHTML=usedCauses.map(c=>`<span class="legend-name"><i class="dot" style="background:${{DATA.causeColors[c]||"#98a2b3"}}"></i>${{c}}</span>`).join("");
  const issueEntries=Object.entries(cross);
  if(!issueEntries.length) {{
    document.querySelector("#cause-cross-chart").innerHTML=`<div class="subtitle">该范围暂无记录</div>`;
    return;
  }}
  const maxTotal=Math.max(...issueEntries.map(([,causes])=>Object.values(causes).reduce((sum,n)=>sum+n,0)),1);
  const rowsHtml=issueEntries.map(([issue,causes])=>{{
    const entries=causeOrder.filter(c=>causes[c]).map(c=>[c,causes[c]]);
    const total=entries.reduce((sum,x)=>sum+x[1],0);
    const segments=entries.map(([cause,n])=>`<div class="cross-seg" style="width:${{n/maxTotal*100}}%;background:${{DATA.causeColors[cause]||"#98a2b3"}}" title="${{cause}}：${{n}}">${{n/maxTotal>=.055?n:""}}</div>`).join("");
    return `<div><div class="cross-head"><strong>${{issue}}</strong><span>${{total}} 次组合命中</span></div><div class="cross-stack">${{segments}}</div></div>`;
  }}).join("");
  document.querySelector("#cause-cross-chart").innerHTML=`<div class="cross-axis"><span>0</span><span>统一尺度上限：${{maxTotal}}</span></div>${{rowsHtml}}`;
}}
const tabs=document.querySelector("#reason-tabs");
tabs.innerHTML=scopes.map((s,i)=>`<button class="tab ${{i===0?"active":""}}" data-scope="${{s}}">${{s}}</button>`).join("");
tabs.addEventListener("click",e=>{{
  if(!e.target.matches(".tab")) return;
  tabs.querySelectorAll(".tab").forEach(x=>x.classList.remove("active"));
  e.target.classList.add("active"); renderCross(e.target.dataset.scope);
}});
renderCross("总览");

const exampleGroups=Object.keys(DATA.examples||{{}});
const causeSort=Object.keys(DATA.causeColors);
function renderExamples(group) {{
  const items=[...(DATA.examples[group]||[])].sort(
    (a,b)=>{{
      const ai=causeSort.indexOf(a.cause), bi=causeSort.indexOf(b.cause);
      return (ai<0?causeSort.length:ai)-(bi<0?causeSort.length:bi);
    }}
  );
  document.querySelector("#example-grid").innerHTML=items.map(item=>`
    <article class="example-card">
      <div class="example-copy">
        <div class="example-top"><h3>${{item.cause}}</h3><a class="example-link" href="${{item.sourceLink}}" target="_blank">${{item.sheet}} · 第 ${{item.row}} 行 ↗</a></div>
        <p class="example-desc"><strong>${{item.grade}}</strong> · 问题：${{item.problem||"无明显问题"}}<br><strong>归因/解法：</strong>${{item.cause_text||"—"}}<br>
        <span class="tag">${{item.video_file}}</span><span class="tag">${{item.image_file}}</span></p>
      </div>
      <div class="media-grid">
        <div class="media-item"><span class="media-label">REFERENCE 原视频</span><video controls preload="metadata" src="${{item.media.reference}}"></video></div>
        <div class="media-item"><span class="media-label">PROMPT 图片</span><img loading="lazy" src="${{item.media.prompt}}" alt="Prompt image"></div>
        <div class="media-item"><span class="media-label">视频生成结果</span><video controls preload="metadata" src="${{item.media.result}}"></video></div>
      </div>
    </article>`).join("");
}}
const exampleTabs=document.querySelector("#example-tabs");
exampleTabs.innerHTML=exampleGroups.map((g,i)=>`<button class="tab ${{i===0?"active":""}}" data-group="${{g}}">${{g}}（${{(DATA.examples[g]||[]).length}}）</button>`).join("");
exampleTabs.addEventListener("click",e=>{{
  if(!e.target.matches(".tab")) return;
  exampleTabs.querySelectorAll(".tab").forEach(x=>x.classList.remove("active"));
  e.target.classList.add("active"); renderExamples(e.target.dataset.group);
}});
if(exampleGroups.length) renderExamples(exampleGroups[0]);
</script>
</body>
</html>
"""


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    # 清理旧的样例素材目录，避免残留旧分组（按评级/含联系图）的文件
    if EXAMPLE_ASSET_DIR.is_dir():
        shutil.rmtree(EXAMPLE_ASSET_DIR)
    EXAMPLE_ASSET_DIR.mkdir(parents=True, exist_ok=True)
    rows = load_rows()
    enrich(rows)
    data = build_data(rows)
    data["examples"] = prepare_examples(rows)
    write_detail(rows)
    HTML_PATH.write_text(render_html(data), encoding="utf-8")
    print(f"总记录: {len(rows)}")
    print(f"评级分布: {dict(Counter(r['grade'] for r in rows))}")
    for issue in EXAMPLE_GROUPS:
        items = data["examples"].get(issue, [])
        refs = len({item["video_file"] for item in items})
        prompts = len({item["image_file"] for item in items})
        causes = sorted({item["cause"] for item in items})
        print(
            f"样例[{issue}]: {len(items)} 个, reference 唯一 {refs}, "
            f"prompt 唯一 {prompts}, 归因覆盖 {causes}"
        )
    print(f"HTML: {HTML_PATH.relative_to(ROOT)}")
    print(f"明细: {DETAIL_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
