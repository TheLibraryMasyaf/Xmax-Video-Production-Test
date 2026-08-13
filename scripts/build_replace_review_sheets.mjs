#!/usr/bin/env node
// 为替换测试（Test4）生成每条记录的评审联系图（增量版）。
// 每条记录一张 JPG：reference 原视频抽帧（3帧） + prompt 图片 + 结果视频抽帧（6帧）。
// 输出：测试结果/评审素材/<test>_<tag>/row_*.jpg + review_index.csv
//
// 增量行为（支持“边生成边评审”流水线）：
//   1. 默认只处理“结果文件已存在且联系图尚未生成”的记录（跳过已生成，可反复运行）
//   2. review_index.csv 为合并模式：读旧 index + 追加新增记录去重后完整写回（不覆盖旧记录）
//   3. 用 --only 可强制重建指定记录
//
// 用法：
//   node xmax-test/scripts/build_replace_review_sheets.mjs [--limit N] [--only ROWS] [--test <名>] [--tag <tag>]
//   --only 接受逗号分隔的 row 号或输出文件名，仅生成指定记录（不做增量跳过）
//   --test 测试目录名（默认 test4）；--tag 评审目录后缀（默认 replace）

import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..", "..");
const REF_DIR = path.join(ROOT, "reference素材图片", "reference原视频");
const CLOTH_DIR = path.join(ROOT, "prompt素材图片-服装");
const CHAR_DIR = path.join(ROOT, "prompt素材图片-人物");

function argValue(name, fallback) {
  const eq = process.argv.find((a) => a.startsWith(`--${name}=`));
  if (eq) return eq.slice(`--${name}=`.length);
  const argv = process.argv.slice(2);
  const idx = argv.indexOf(`--${name}`);
  return idx >= 0 && argv[idx + 1] ? argv[idx + 1] : fallback;
}
const TEST_NAME = argValue("test", "test4");
const TAG = argValue("tag", "replace");
const RESULT_DIR = path.join(ROOT, "测试结果", TEST_NAME);
const PLAN_FILE = path.join(RESULT_DIR, "test_plan.json");
const RESULTS_CSV = path.join(RESULT_DIR, "results.csv");
const OUTPUT = path.join(ROOT, "测试结果", "评审素材", `${TEST_NAME}_${TAG}`);

const LIMIT_ARG = process.argv.find((arg) => arg.startsWith("--limit="));
const ONLY_ARG = process.argv.find((arg) => arg.startsWith("--only="));
const argv = process.argv.slice(2);
const LIMIT = LIMIT_ARG
  ? Number(LIMIT_ARG.slice("--limit=".length))
  : argv.includes("--limit")
    ? Number(argv[argv.indexOf("--limit") + 1])
    : 0;
const ONLY = ONLY_ARG
  ? new Set(ONLY_ARG.slice("--only=".length).split(",").map((s) => s.trim()).filter(Boolean))
  : null;

function playwrightChromeCandidates() {
  const cache = path.join(os.homedir(), "Library", "Caches", "ms-playwright");
  if (!fs.existsSync(cache)) return [];
  return fs
    .readdirSync(cache)
    .filter((name) => /^chromium-\d+$/.test(name))
    .sort()
    .reverse()
    .map((name) =>
      path.join(
        cache,
        name,
        "chrome-mac-arm64",
        "Google Chrome for Testing.app",
        "Contents",
        "MacOS",
        "Google Chrome for Testing",
      ),
    );
}

const SYSTEM_BROWSER_CANDIDATES = [
  process.env.XMAX_BROWSER_EXECUTABLE,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
  ...playwrightChromeCandidates(),
].filter(Boolean);

function contentType(file) {
  const ext = path.extname(file).toLowerCase();
  return {
    ".mp4": "video/mp4",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
  }[ext] || "application/octet-stream";
}

function sendFile(request, response, file) {
  const stat = fs.statSync(file);
  response.setHeader("Content-Type", contentType(file));
  response.setHeader("Accept-Ranges", "bytes");
  response.setHeader("Content-Length", stat.size);
  response.writeHead(200);
  fs.createReadStream(file).pipe(response);
}

async function startServer(fileMap) {
  const server = http.createServer((request, response) => {
    const url = new URL(request.url, "http://127.0.0.1");
    if (url.pathname === "/") {
      response.setHeader("Content-Type", "text/html; charset=utf-8");
      response.end("<!doctype html><meta charset=utf-8><body></body>");
      return;
    }
    const file = fileMap.get(url.pathname);
    if (!file || !fs.existsSync(file)) {
      response.writeHead(404).end("not found");
      return;
    }
    sendFile(request, response, file);
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  return { server, origin: `http://127.0.0.1:${address.port}` };
}

async function captureFrames(page, url, count) {
  const frames = await page.evaluate(async (videoUrl) => {
    const video = document.createElement("video");
    video.muted = true;
    video.playsInline = true;
    video.preload = "auto";
    video.src = videoUrl;
    document.body.appendChild(video);
    await new Promise((resolve, reject) => {
      video.onloadedmetadata = resolve;
      video.onerror = () => reject(new Error(`视频加载失败: ${videoUrl}`));
      video.load();
    });
    const duration = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : 1;
    const frames = [];
    const FRAME_COUNT = 6;
    for (let i = 0; i < FRAME_COUNT; i++) {
      const time = (i + 0.5) / FRAME_COUNT * duration;
      video.currentTime = Math.max(0, time);
      await new Promise((resolve) => {
        const done = () => { video.removeEventListener("seeked", done); resolve(); };
        video.addEventListener("seeked", done);
      });
      const canvas = document.createElement("canvas");
      canvas.width = 256;
      canvas.height = 288;
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "#000";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      const scale = Math.min(canvas.width / video.videoWidth, canvas.height / video.videoHeight);
      const width = video.videoWidth * scale;
      const height = video.videoHeight * scale;
      ctx.drawImage(video, (canvas.width - width) / 2, (canvas.height - height) / 2, width, height);
      frames.push(canvas.toDataURL("image/jpeg", 0.82));
    }
    video.remove();
    return { duration, frames };
  }, url);
  // 返回 count 帧（从全部帧中等间隔取）
  const result = [];
  const all = frames.frames;
  for (let i = 0; i < count; i++) {
    const idx = Math.min(all.length - 1, Math.floor((i + 0.5) / count * all.length));
    result.push(all[idx]);
  }
  return { duration: frames.duration, frames: result };
}

function loadPlan() {
  if (!fs.existsSync(PLAN_FILE)) {
    throw new Error("请先运行 python3 xmax-test/scripts/prepare_replace_test_plan.py 生成计划");
  }
  const plan = JSON.parse(fs.readFileSync(PLAN_FILE, "utf8"));
  if (!plan.combos?.length) throw new Error("计划中没有组合");
  return plan.combos;
}

function loadResults() {
  if (!fs.existsSync(RESULTS_CSV)) return null;
  const text = fs.readFileSync(RESULTS_CSV, "utf8");
  const lines = text.split(/\r?\n/).filter((l) => l.trim());
  if (lines.length < 2) return null;
  const headers = lines[0].split(",");
  return lines.slice(1).map((line) => {
    const cells = [];
    let current = "";
    let inQuote = false;
    for (const ch of line) {
      if (inQuote) {
        if (ch === '"') {
          if (current.endsWith('""')) {
            current = current.slice(0, -1) + '"';
          } else {
            inQuote = false;
            current += ch;
          }
        } else {
          current += ch;
        }
      } else if (ch === '"') {
        inQuote = true;
      } else if (ch === ",") {
        cells.push(current);
        current = "";
      } else {
        current += ch;
      }
    }
    cells.push(current);
    const obj = {};
    headers.forEach((h, i) => { obj[h.trim()] = (cells[i] ?? "").trim(); });
    return obj;
  });
}

function csvEscape(value) {
  const text = String(value ?? "");
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

function splitCsvLine(line) {
  const cells = [];
  let current = "";
  let inQuote = false;
  for (const ch of line) {
    if (inQuote) {
      if (ch === '"') {
        if (current.endsWith('""')) {
          current = current.slice(0, -1) + '"';
        } else {
          inQuote = false;
          current += ch;
        }
      } else {
        current += ch;
      }
    } else if (ch === '"') {
      inQuote = true;
    } else if (ch === ",") {
      cells.push(current);
      current = "";
    } else {
      current += ch;
    }
  }
  cells.push(current);
  return cells.map((c) => c.trim());
}

function writeIndex(records) {
  const headers = [
    "sheet", "row", "result_file", "video_file", "image_file", "prompt_text",
    "result_duration", "result_near_duplicate_pairs", "batch_file",
  ];
  // 合并模式：先读已有 index，按 result_file 去重合并（新记录覆盖旧记录），
  // 避免分批生成联系图时覆盖掉先前已写入的索引行。
  const merged = new Map();
  const indexFile = path.join(OUTPUT, "review_index.csv");
  if (fs.existsSync(indexFile)) {
    const text = fs.readFileSync(indexFile, "utf8").replace(/^\uFEFF/, "");
    const lines = text.split(/\r?\n/).filter((l) => l.trim());
    for (const line of lines.slice(1)) {
      const cells = splitCsvLine(line);
      const obj = {};
      headers.forEach((h, i) => { obj[h] = cells[i] ?? ""; });
      if (obj.result_file) merged.set(obj.result_file, obj);
    }
  }
  for (const record of records) {
    if (record.result_file) merged.set(record.result_file, record);
  }
  const body = [headers.join(","), ...[...merged.values()].map((record) =>
    headers.map((key) => csvEscape(record[key])).join(","))].join("\r\n");
  fs.writeFileSync(indexFile, `\uFEFF${body}\r\n`, "utf8");
}

const plan = loadPlan();
const results = loadResults();
const records = plan.map((combo, index) => {
  const row = 2 + index;
  const status = results?.find((r) => r.result_file === combo.output)?.status ?? "";
  return {
    sheet: combo.play,
    row,
    result_file: combo.output,
    video_file: combo.video_file,
    image_file: combo.image_file,
    prompt_text: combo.prompt_text,
    status: status || "unknown",
    resultPath: path.join(RESULT_DIR, combo.output),
    refPath: path.join(REF_DIR, combo.video_file),
    imagePath: combo.image_file?.startsWith("cloth_")
      ? path.join(CLOTH_DIR, combo.image_file)
      : path.join(CHAR_DIR, combo.image_file),
  };
}).filter((r) => {
  if (ONLY) return true; // --only 时若文件缺失会在下方统一报错
  if (!fs.existsSync(r.resultPath)) return false;
  // 增量模式：结果已存在但联系图尚未生成时才处理，避免重复生成（支持边生成边跑）
  const outFile = path.join(OUTPUT, `row_${String(r.row).padStart(3, "0")}_${r.result_file.replace(/\.mp4$/, "")}.jpg`);
  return !fs.existsSync(outFile);
});

let filtered = records;
if (ONLY) {
  filtered = filtered.filter((r) =>
    ONLY.has(String(r.row)) || ONLY.has(r.result_file) || ONLY.has(String(r.row - 1)),
  );
}
if (LIMIT > 0) filtered = filtered.slice(0, LIMIT);

if (!filtered.length) {
  console.log("没有符合条件的记录");
  process.exit(0);
}

for (const record of filtered) {
  for (const key of ["resultPath", "refPath", "imagePath"]) {
    if (!fs.existsSync(record[key])) throw new Error(`缺少文件：${record[key]}`);
  }
}
fs.mkdirSync(OUTPUT, { recursive: true });

const fileMap = new Map();
filtered.forEach((record, index) => {
  record.refUrl = `/ref/${index}`;
  record.imageUrl = `/image/${index}`;
  record.resultUrl = `/result/${index}`;
  fileMap.set(record.refUrl, record.refPath);
  fileMap.set(record.imageUrl, record.imagePath);
  fileMap.set(record.resultUrl, record.resultPath);
});
const { server, origin } = await startServer(fileMap);

const browserExecutable = SYSTEM_BROWSER_CANDIDATES.find((c) => c && fs.existsSync(c));
const browser = await chromium.launch({
  ...(browserExecutable ? { executablePath: browserExecutable } : {}),
  headless: true,
  args: ["--autoplay-policy=no-user-gesture-required"],
});

try {
  const page = await browser.newPage({ viewport: { width: 2048, height: 900 }, deviceScaleFactor: 1 });
  await page.goto(origin);
  let completed = 0;
  for (const record of filtered) {
    const ref = await captureFrames(page, `${origin}${record.refUrl}`, 3);
    const result = await captureFrames(page, `${origin}${record.resultUrl}`, 6);
    record.result_duration = result.duration.toFixed(2);
    record.result_near_duplicate_pairs = result.nearDuplicatePairs ?? "";
    await page.setContent(`<!doctype html><meta charset="utf-8"><style>
      *{box-sizing:border-box}body{margin:0;background:#181818;color:#fff;font:13px Arial,"Microsoft YaHei",sans-serif}
      .row{height:340px;border-bottom:2px solid #555;padding:6px;display:grid;grid-template-columns:220px 220px 560px 1fr;gap:8px;align-items:center}
      .meta{line-height:1.5;word-break:break-all}.title{font-size:17px;font-weight:700;color:#8ed0ff}.tag{color:#ffd580}
      .ref{width:200px;height:300px;object-fit:contain;background:#111}.img{width:200px;height:300px;object-fit:contain;background:#111}
      .frames{display:flex;gap:2px;align-items:center;overflow:hidden}.frames img{width:128px;height:144px;object-fit:contain;background:#111}
      .section{font-size:12px;color:#bbb;margin-bottom:4px}
    </style><body>
      <div class="row">
        <div class="meta"><div class="title">${record.sheet} R${record.row}</div><div>${record.result_file}</div><div class="tag">ref ${record.video_file} / ${record.image_file}</div><div class="tag">结果 ${record.result_duration}s</div></div>
        <div><div class="section">PROMPT 图片</div><img class="img" src="${origin}${record.imageUrl}"></div>
        <div><div class="section">REFERENCE 原视频 · 3帧</div><div class="frames">${ref.frames.map((frame) => `<img src="${frame}">`).join("")}</div></div>
        <div><div class="section">RESULT · ${result.duration.toFixed(2)}s</div><div class="frames">${result.frames.map((frame) => `<img src="${frame}">`).join("")}</div></div>
      </div></body>`);
    await page.waitForLoadState("networkidle");
    const outputFile = path.join(OUTPUT, `row_${String(record.row).padStart(3, "0")}_${record.result_file.replace(/\.mp4$/, "")}.jpg`);
    await page.screenshot({ path: outputFile, fullPage: true, type: "jpeg", quality: 80 });
    record.batch_file = path.relative(ROOT, outputFile);
    completed += 1;
    console.log(`${completed}/${filtered.length} ${record.result_file} -> ${path.relative(ROOT, outputFile)}`);
    await page.goto(origin);
  }
  writeIndex(filtered);
} finally {
  await browser.close();
  await new Promise((resolve) => server.close(resolve));
}
console.log(`完成：${filtered.length} 条，输出 ${path.relative(ROOT, OUTPUT)}`);
