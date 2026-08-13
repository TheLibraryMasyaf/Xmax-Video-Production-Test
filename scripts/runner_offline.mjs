// 离线 API 批量生成 runner（替换在线 realtime API）
// 流程：上传素材到COS(缓存URL) → 批量提交 offline-task → 轮询 → 下载结果 → 写 results.csv
// 用法：
//   node runner_offline.mjs --quality=hd --batch=50 --limit=10 --offset=0 --output=test4_offline
//   --skip-upload     跳过上传（复用已有缓存）
//   --max-active=N    同时活跃任务数上限（服务端限制100，默认50）
//   --resume          只跑 results.csv 中缺失的结果
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import COS from "cos-nodejs-sdk-v5";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "../..");
const REF_DIR = path.join(ROOT, "reference素材图片/reference原视频");
const CLOTH_DIR = path.join(ROOT, "prompt素材图片-服装");
const CHAR_DIR = path.join(ROOT, "prompt素材图片-人物");
const PLAN_FILE = path.join(ROOT, "测试结果/test4/test_plan.json");

const args = {};
for (const a of process.argv.slice(2)) {
  const m = a.match(/^--([^=]+)=(.*)$/);
  if (m) args[m[1]] = m[2];
  else args[a.replace(/^--/, "")] = true;
}

// API key 读取顺序: --key 参数 > xmax-test/api_key.txt > 小批量候选测试/API_KEY.txt
function resolveApiKey() {
  if (args.key) return args.key;
  const candidates = [
    path.join(ROOT, "xmax-test", "api_key.txt"),
    path.join(ROOT, "小批量候选测试", "API_KEY.txt"),
  ];
  for (const file of candidates) {
    if (fs.existsSync(file)) {
      const key = fs.readFileSync(file, "utf8").trim();
      if (key) return key;
    }
  }
  throw new Error("未找到 API key，请通过 --key 参数或 api_key.txt 提供");
}
const apiKey = resolveApiKey();
const baseUrl = args.baseUrl || "https://api.xmaxai.com/open/api/v1";
const quality = args.quality || "hd";
const batchSize = Math.max(1, Math.min(100, Number(args.batch) || 50));
const maxActive = Math.max(1, Math.min(100, Number(args["max-active"]) || 50));
const limit = args.limit ? Number(args.limit) : Infinity;
const offset = Number(args.offset) || 0;
const outputDirName = args.output || "test4_offline";
const RESULT_DIR = path.join(ROOT, "测试结果", outputDirName);
const MANIFEST = path.join(RESULT_DIR, "results.csv");
const CACHE_FILE = path.join(RESULT_DIR, "offline_upload_cache.json");
const TASK_FILE = path.join(RESULT_DIR, "offline_tasks.json");
const POLL_INTERVAL_MS = Number(args.poll) || 8000;
const MAX_TASK_WAIT_MS = Number(args["task-timeout"]) || 60 * 60 * 1000;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function apiFetch(method, apiPath, body) {
  const res = await fetch(`${baseUrl}${apiPath}`, {
    method,
    headers: {
      "X-Api-Key": apiKey,
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let payload;
  try {
    payload = await res.json();
  } catch {
    throw new Error(`API 响应非JSON: HTTP ${res.status} ${apiPath}`);
  }
  if (!res.ok || payload.success !== true) {
    throw new Error(`API失败 ${method} ${apiPath}: code=${payload.code} message=${payload.message || ""} raw=${JSON.stringify(payload).slice(0, 300)}`);
  }
  return payload.data;
}

// ---------- 素材上传 ----------
async function getSts() {
  return apiFetch("GET", "/cos/sts");
}

let cosClient = null;
let stsCache = null;
let stsFetchedAt = 0;
const STS_TTL_MS = 25 * 60 * 1000;

async function getCosClient() {
  if (cosClient && Date.now() - stsFetchedAt < STS_TTL_MS) return cosClient;
  const sts = await getSts();
  stsCache = sts;
  stsFetchedAt = Date.now();
  cosClient = new COS({
    SecretId: sts.credentials.accessKeyId,
    SecretKey: sts.credentials.secretAccessKey,
    SecurityToken: sts.credentials.sessionToken,
  });
  return cosClient;
}

async function uploadFile(localPath, remoteName) {
  const cos = await getCosClient();
  const sts = stsCache;
  const key = `${sts.prefix}${Date.now()}_${remoteName}`;
  const contentType = localPath.endsWith(".mp4")
    ? "video/mp4"
    : /\.jpe?g$/i.test(localPath)
      ? "image/jpeg"
      : /\.png$/i.test(localPath)
        ? "image/png"
        : "application/octet-stream";
  const data = await cos.putObject({
    Bucket: sts.bucket,
    Region: sts.region,
    Key: key,
    Body: fs.createReadStream(localPath),
    ContentType: contentType,
  });
  return `https://${sts.bucket}.cos.${sts.region}.myqcloud.com/${key}`;
}

async function ensureUploaded(localPath, cache, remoteName) {
  const abs = path.resolve(localPath);
  if (cache[abs]) return cache[abs];
  console.log(`  上传: ${path.basename(abs)}`);
  const url = await uploadFile(abs, remoteName || path.basename(abs));
  cache[abs] = url;
  fs.writeFileSync(CACHE_FILE, JSON.stringify(cache, null, 2));
  return url;
}

async function uploadAllAssets(combos) {
  console.log("=== 上传素材到 COS ===");
  fs.mkdirSync(RESULT_DIR, { recursive: true });
  const cache = fs.existsSync(CACHE_FILE)
    ? JSON.parse(fs.readFileSync(CACHE_FILE, "utf8"))
    : {};
  const videoPaths = new Set();
  const imagePaths = new Set();
  for (const c of combos) {
    videoPaths.add(path.join(REF_DIR, c.video_file));
    if (c.image_file) {
      const dir = c.play === "更换服装" ? CLOTH_DIR : CHAR_DIR;
      imagePaths.add(path.join(dir, c.image_file));
    }
    if (c.capture_file) {
      videoPaths.add(path.join(REF_DIR, c.capture_file));
    }
  }
  const urlMap = {};
  for (const vp of videoPaths) {
    urlMap[vp] = await ensureUploaded(vp, cache, path.basename(vp));
  }
  for (const ip of imagePaths) {
    urlMap[ip] = await ensureUploaded(ip, cache, path.basename(ip));
  }
  console.log(`素材上传完成: 视频 ${videoPaths.size} 个, 图片 ${imagePaths.size} 个`);
  return urlMap;
}

// ---------- 任务提交/轮询/下载 ----------
async function submitTask({ prompt, refVideoPath, refImagePath }) {
  const body = { prompt, refVideoPath, quality };
  if (refImagePath) body.refImagePath = refImagePath;
  const data = await apiFetch("POST", "/offline-task", body);
  return data;
}

async function queryTask(uid) {
  return apiFetch("GET", `/offline-task/${uid}`);
}

async function waitTaskDone(uid, taskMeta) {
  const start = Date.now();
  let lastStatus = "";
  while (Date.now() - start < MAX_TASK_WAIT_MS) {
    const task = await queryTask(uid);
    lastStatus = task.status;
    if (task.status === "completed") return task;
    if (task.status === "error") throw new Error(`任务error: ${JSON.stringify(task).slice(0, 400)}`);
    await sleep(POLL_INTERVAL_MS);
  }
  throw new Error(`任务超时(${MAX_TASK_WAIT_MS}ms) status=${lastStatus}`);
}

async function downloadResult(url, destPath) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`下载失败 HTTP ${res.status}: ${url}`);
  const buf = Buffer.from(await res.arrayBuffer());
  fs.writeFileSync(destPath, buf);
  return buf.length;
}

// ---------- CSV ----------
const CSV_COLUMNS = [
  "result_file",
  "feed_file",
  "slot",
  "play",
  "mode",
  "video_file",
  "image_file",
  "capture_file",
  "prompt_text",
  "status",
  "attempt",
  "bytes",
  "elapsed_ms",
  "started_at",
  "completed_at",
  "error",
  "task_uid",
  "quality",
  "charge_points",
  "billable_seconds",
];

function csvEscape(v) {
  const s = v === null || v === undefined ? "" : String(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function writeCsv(file, rows) {
  const lines = [CSV_COLUMNS.join(",")];
  for (const r of rows) {
    lines.push(CSV_COLUMNS.map((c) => csvEscape(r[c])).join(","));
  }
  fs.writeFileSync(file, lines.join("\n"), "utf8");
}

function loadExistingRows() {
  if (!fs.existsSync(MANIFEST)) return [];
  const lines = fs.readFileSync(MANIFEST, "utf8").trim().split("\n");
  if (lines.length <= 1) return [];
  const headers = lines[0].split(",");
  return lines.slice(1).map((line) => {
    // 简单解析：按逗号分割（字段内无逗号）
    const vals = line.split(",");
    const row = {};
    headers.forEach((h, i) => {
      row[h] = vals[i] !== undefined ? vals[i] : "";
    });
    return row;
  });
}

// ---------- 主流程 ----------
async function main() {
  console.log(`离线runner: baseUrl=${baseUrl} quality=${quality} batch=${batchSize} maxActive=${maxActive}`);
  console.log(`输出目录: ${RESULT_DIR}`);

  const plan = JSON.parse(fs.readFileSync(PLAN_FILE, "utf8"));
  const combos = plan.combos;
  console.log(`组合总数: ${combos.length}`);

  const existingRows = loadExistingRows();
  const doneFiles = new Set(existingRows.filter((r) => r.status === "success").map((r) => r.result_file));
  const failedFiles = new Set(existingRows.filter((r) => r.status === "failed").map((r) => r.result_file));

  const urlMap = await uploadAllAssets(combos);

  const tasks = args.resume
    ? combos.filter((c) => !doneFiles.has(c.output))
    : combos;
  const sliced = tasks.slice(offset, limit === Infinity ? undefined : offset + limit);
  console.log(`本次待生成: ${sliced.length} 条 (offset=${offset} limit=${limit === Infinity ? "∞" : limit})`);

  const rows = existingRows.filter((r) => !failedFiles.has(r.result_file) || true);
  const rowsByFile = new Map(rows.map((r) => [r.result_file, r]));
  // 已完成的跳过
  const todo = sliced.filter((c) => !doneFiles.has(c.output));
  console.log(`跳过已完成: ${sliced.length - todo.length} 条, 实际执行: ${todo.length} 条`);

  let executed = 0;
  const taskStore = fs.existsSync(TASK_FILE)
    ? JSON.parse(fs.readFileSync(TASK_FILE, "utf8"))
    : {};

  for (let i = 0; i < todo.length; i += batchSize) {
    const chunk = todo.slice(i, i + batchSize);
    console.log(`\n===== 批次 ${i / batchSize + 1} (${chunk.length} 条) =====`);
    const submitted = [];
    for (const combo of chunk) {
      const output = combo.output;
      const target = path.join(RESULT_DIR, output);
      if (fs.existsSync(target) && fs.statSync(target).size > 0 && doneFiles.has(output)) {
        console.log(`  已存在: ${output}`);
        continue;
      }
      const refVideoPath = urlMap[path.join(REF_DIR, combo.video_file)];
      const imagePath = combo.image_file
        ? path.join(combo.play === "更换服装" ? CLOTH_DIR : CHAR_DIR, combo.image_file)
        : null;
      const refImagePath = imagePath ? urlMap[imagePath] : undefined;
      let task;
      try {
        task = await submitTask({
          prompt: combo.prompt_text,
          refVideoPath,
          refImagePath,
        });
        taskStore[combo.output] = {
          task_uid: task.uid,
          submitted_at: new Date().toISOString(),
          combo,
        };
        fs.writeFileSync(TASK_FILE, JSON.stringify(taskStore, null, 2));
        submitted.push({ combo, taskUid: task.uid });
        console.log(`  提交 ${output} -> ${task.uid}`);
      } catch (e) {
        console.error(`  提交失败 ${output}: ${e.message}`);
        rowsByFile.set(output, {
          result_file: output,
          feed_file: combo.feed,
          slot: combo.slot,
          play: combo.play,
          mode: combo.mode,
          video_file: combo.video_file,
          image_file: combo.image_file || "",
          capture_file: combo.capture_file || "",
          prompt_text: combo.prompt_text,
          status: "failed",
          attempt: 1,
          bytes: 0,
          elapsed_ms: "",
          started_at: new Date().toISOString(),
          completed_at: new Date().toISOString(),
          error: e.message,
          task_uid: "",
          quality,
          charge_points: "",
          billable_seconds: "",
        });
      }
    }

    // 轮询：维护活跃集合，用信号量控制并发轮询
    const active = new Set();
    const results = [];
    const queue = [...submitted];
    while (queue.length > 0 || active.size > 0) {
      while (queue.length > 0 && active.size < maxActive) {
        const item = queue.shift();
        active.add(item.taskUid);
        (async () => {
          try {
            const task = await waitTaskDone(item.taskUid, item);
            results.push({ item, task, ok: true, error: "" });
          } catch (e) {
            results.push({ item, task: null, ok: false, error: e.message });
          } finally {
            active.delete(item.taskUid);
          }
        })();
      }
      if (active.size > 0) {
        await sleep(3000);
      }
    }

    // 下载结果
    for (const { item, task, ok, error } of results) {
      const combo = item.combo;
      const output = combo.output;
      const target = path.join(RESULT_DIR, output);
      const startedAt = taskStore[output]?.submitted_at || new Date().toISOString();
      if (!ok) {
        console.error(`  FAILED ${output}: ${error}`);
        rowsByFile.set(output, {
          result_file: output,
          feed_file: combo.feed,
          slot: combo.slot,
          play: combo.play,
          mode: combo.mode,
          video_file: combo.video_file,
          image_file: combo.image_file || "",
          capture_file: combo.capture_file || "",
          prompt_text: combo.prompt_text,
          status: "failed",
          attempt: 1,
          bytes: 0,
          elapsed_ms: "",
          started_at: startedAt,
          completed_at: new Date().toISOString(),
          error,
          task_uid: item.taskUid,
          quality,
          charge_points: task?.chargePoints ?? "",
          billable_seconds: task?.billableDurationSeconds ?? "",
        });
        continue;
      }
      try {
        const bytes = await downloadResult(task.result.result_url, target);
        executed += 1;
        rowsByFile.set(output, {
          result_file: output,
          feed_file: combo.feed,
          slot: combo.slot,
          play: combo.play,
          mode: combo.mode,
          video_file: combo.video_file,
          image_file: combo.image_file || "",
          capture_file: combo.capture_file || "",
          prompt_text: combo.prompt_text,
          status: "success",
          attempt: 1,
          bytes,
          elapsed_ms: "",
          started_at: startedAt,
          completed_at: new Date().toISOString(),
          error: "",
          task_uid: item.taskUid,
          quality,
          charge_points: task.chargePoints ?? "",
          billable_seconds: task.billableDurationSeconds ?? "",
        });
        console.log(`  完成 ${output} (${bytes} bytes) charge=${task.chargePoints}`);
      } catch (e) {
        console.error(`  下载失败 ${output}: ${e.message}`);
        rowsByFile.set(output, {
          result_file: output,
          feed_file: combo.feed,
          slot: combo.slot,
          play: combo.play,
          mode: combo.mode,
          video_file: combo.video_file,
          image_file: combo.image_file || "",
          capture_file: combo.capture_file || "",
          prompt_text: combo.prompt_text,
          status: "failed",
          attempt: 1,
          bytes: 0,
          elapsed_ms: "",
          started_at: startedAt,
          completed_at: new Date().toISOString(),
          error: e.message,
          task_uid: item.taskUid,
          quality,
          charge_points: task?.chargePoints ?? "",
          billable_seconds: task?.billableDurationSeconds ?? "",
        });
      }
      // 每完成一个就写一次 CSV，支持中断续跑
      writeCsv(MANIFEST, [...rowsByFile.values()]);
    }
    writeCsv(MANIFEST, [...rowsByFile.values()]);
  }

  const finalRows = [...rowsByFile.values()];
  writeCsv(MANIFEST, finalRows);
  const ok = finalRows.filter((r) => r.status === "success").length;
  const bad = finalRows.filter((r) => r.status === "failed").length;
  console.log(`\n全部完成: 成功 ${ok}, 失败 ${bad}`);
  console.log(`RESULT_DIR=${path.relative(ROOT, RESULT_DIR)}`);
}

main().catch((e) => {
  console.error("RUNNER FAILED:", e?.stack || e);
  process.exit(1);
});
