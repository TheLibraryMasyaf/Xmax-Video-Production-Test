# XMAX 视频生成测试工作流（xmax-test）

> 本目录是一份**自包含的、可交付的工作流包**：任何一个没有本对话上下文的 agent（或工程师），
> 只要按本 README 与 `SKILL.md` 的指引逐步执行，即可完整复现「素材下载 → 测试计划 → 离线 API 生成 →
> codex CLI 评测 → 飞书上传 → Dashboard」的端到端测试流程。
> 包内已内置**默认 reference 素材**（21 个，见 `reference素材图片/`），开箱即可开始测试。

## 0. 适用范围（重要，先读）

本工作流**与玩法无关**：所有核心阶段（离线 API 生成 / codex 评测 / 飞书上传 / Dashboard）
都只消费三个标准中间产物——`test_plan.json`（组合）、`results.csv`（生成结果）、`review_index.csv`（评审记录），
**不关心具体是哪种玩法**。

- 本仓库以「更换服装 / 更换角色」作为**首个落地示例**，因此脚本名含 `_replace`（如 `prepare_replace_test_plan.py`）；
  这**不代表**只能做替换类测试——做舞蹈 / 手势舞 / 运镜 / 召唤等新玩法时，只需：
  1. 新增/修改「素材下载」与「计划生成」两个玩法相关脚本（§3.5 有逐步指引）；
  2. 其余阶段**原样复用**（必要时传 `--test <名> --tag <玩法tag>` 区分目录）。
- 目录命名里带 `_replace` 后缀的是「首例约定」，新玩法建议用 `_dance` / `_gesture` / `_summon` 等 tag（见 `docs/命名规则.md` §2）。

---

## 1. 工作流总览

**默认模式 = 同步流水线**：离线生成（runner）全量跑的同时，下游三个环节（联系图 → codex 评测 → 飞书上传）
以**增量方式**跟随推进——生成完成多少条，评审/评测/上传就跟进多少条，无需等 400 条全部生成完才开始评测。

```mermaid
flowchart LR
    A[飞书云文件<br/>下载素材] --> B[生成测试计划<br/>test_plan.json]
    B --> C[离线API生成<br/>上传COS+提交任务+轮询+下载]
    C -.新结果视频.-> D[评审联系图<br/>增量:跳过已生成+合并index]
    D -.新联系图.-> E[codex CLI 评测<br/>增量:progress跳过已评测]
    E -.评级.-> F[上传飞书<br/>增量:progress复用行号<br/>D/E/F只写空行]
    C -.每60秒轮询下游.-> D
```

| 阶段 | 脚本 | 输入 | 输出 | 增量能力 |
|---|---|---|---|---|
| ① 素材下载 | `scripts/download_*.py` | 飞书云表格/URL | `reference原视频/`、`prompt素材图片-*/`、`prompt素材视频-*/` | 下载幂等 |
| ② 测试计划 | `scripts/prepare_replace_test_plan.py` | 素材目录 | `测试结果/<test>/test_plan.json` | — |
| ③ 离线生成 | `scripts/runner_offline.mjs` | test_plan + API key | `测试结果/<test>/results.csv` + 结果视频 | 续跑(`--resume`) |
| ④ 评审联系图 | `scripts/build_replace_review_sheets.mjs` | results.csv + 素材 | `评审素材/<test>_<tag>/row_*.jpg` + `review_index.csv` | **增量**:跳过已存在图、index 合并 |
| ⑤ codex 评测 | `scripts/build_replace_codex_assessments.py` | review_index.csv | `评审素材/<test>_<tag>/评审结果.csv` + `codex_assess_progress.json` | **增量**:progress 跳过已评测 |
| ⑥ 飞书上传 | `scripts/upload_replace_results_to_feishu.py` + `apply_replace_assessments_to_feishu.py` | results.csv + 评测结果 | 飞书表格 A/B/C/G 与 D/E/F 列 | **增量**:progress 复用行号、D/E/F 只写空行 |
| ⑦ Dashboard | `scripts/build_replace_dashboard.py` | 评测结果 | `*Dashboard/index.html` + `统计明细.csv` | — |

**同步流水线启动方式**（步骤③和④⑤⑥并行，全部增量幂等可安全反复运行）：

```bash
# 终端 A：全量生成（后台）
nohup node xmax-test/scripts/runner_offline.mjs --output=test4 --batch=50 --max-active=50 \
  > /tmp/replace_gen.log 2>&1 &

# 终端 B：流水线守护（后台，直到“生成结束 && 图/评测/上传数 >= 成功结果数”自动退出）
nohup bash xmax-test/scripts/pipeline_replace.sh test4 replace > /tmp/replace_pipeline.log 2>&1 &
```

> **脚本命名说明**：阶段表中带 `_replace` 的脚本是「更换服装/更换角色」示例的落地命名。
> 除「素材下载」「计划生成」两个阶段外，其余阶段的脚本逻辑与玩法无关——
> 换玩法时无需改动脚本，只需传 `--test <名> --tag <玩法tag>` 指向新的测试目录与评审目录（§3.5 / §4 各步骤均有说明）。

---

## 2. 环境要求（前置依赖）

| 依赖 | 版本/路径 | 用途 |
|---|---|---|
| Node.js | ≥ 18（内置 fetch） | 运行 runner（离线 API 调用） |
| `cos-nodejs-sdk-v5` | 3.x | COS 素材上传（离线 API 需要公网 URL） |
| Python | ≥ 3.10 | 素材下载 / 计划生成 / 评测 / 上传脚本 |
| `lark-cli` | ≥ 1.0.80（已登录 user 身份） | 飞书表格读取 / 附件上传 |
| codex CLI | `/Applications/ChatGPT.app/Contents/Resources/codex` | 多模态视频评测（所有视觉判断走 codex，**助手不得直接看图**） |
| `playwright-core` + 已安装的浏览器 | Chromium/Chrome/Edge | 生成评审联系图（抽帧合成） |

### 2.1 首次安装

```bash
# COS SDK（runner 依赖）
cd xmax-test/scripts
npm init -y
npm install cos-nodejs-sdk-v5

# playwright-core（联系图生成依赖；若 code/ 下已有 node_modules 可直接复用）
npm install playwright-core
```

### 2.2 环境检查

```bash
node --version          # ≥ 18
lark-cli version        # ≥ 1.0.80
ls /Applications/ChatGPT.app/Contents/Resources/codex
```

---

## 3. 目录与命名约定

### 3.1 素材目录（约定名称，可推广）

| 目录 | 内容 | 命名规则 |
|---|---|---|
| `reference素材图片/reference原视频/` | feed 视频（reference 原视频） | `reference_NNN.mp4`（NNN 三位编号） |
| `prompt素材图片-服装/` | 换装 prompt 图片 | `cloth_rowNNN.jpg` |
| `prompt素材图片-人物/` | 换人/换角色 prompt 图片 | `char_rowNNN.jpg` |
| `prompt素材视频-手势舞/` | 手势舞 prompt 视频 | `gesture_rowNNN.mp4` |
| `prompt素材视频-舞蹈（全身）/` | 舞蹈 prompt 视频 | `dance_rowNNN.mp4` |

> **默认素材**：本包已内置 21 个 test1+test2 验证过的 reference 素材（`reference素材图片/`，与上表目录同构），
> 可直接用作 feed 视频 / reference 图片来源；脚本默认仍指向项目根 `reference素材图片/`，
> 如需用包内素材，把包内文件合并到项目根对应目录（命名不变，脚本零改动）。

### 3.2 测试结果目录

```
测试结果/
├── <test>/                 # 离线 API 结果（推荐：results.csv + 结果视频 + 任务缓存 + 上传进度）
├── <test>_offline/         # 旧约定（早期版本输出目录，现建议直接用 <test>/）
├── 评审素材/<test>_<tag>/  # 评审联系图 + review_index.csv + 评测进度 codex_assess_progress.json
```

### 3.3 结果视频命名（推广规则）

`<玩法前缀><ref编号:03d>_<素材前缀><素材编号:03d>.mp4`

| 玩法 | 前缀 | 示例 |
|---|---|---|
| 更换服装 | `ref{NNN}_cloth{NNN}` | `ref001_cloth044.mp4` |
| 更换角色 | `ref{NNN}_char{NNN}` | `ref002_char010.mp4` |

新玩法沿用「`ref{NNN}_{玩法英文前缀}{NNN}`」格式推广，如手势舞 `ref008_gesture002.mp4`。

### 3.4 test_plan.json 结构

```json
{
  "createdAt": "ISO时间",
  "model": "x2.0",
  "note": "玩法说明",
  "combos": [
    {
      "feed": "reference_001",
      "slot": 1,
      "play": "更换服装",
      "mode": "image_ref",
      "video_file": "reference_001.mp4",
      "image_file": "cloth_row044.jpg",
      "capture_file": null,
      "prompt_text": "视频中人物衣服替换成参考图中衣服",
      "output": "ref001_cloth044.mp4"
    }
  ]
}
```

**字段说明**：`slot`（玩法槽位：cloth=1 / char=2）、`play`（玩法名）、`mode`（`image_ref`=参考图模式 / `video_ref`=参考视频模式 / vibex 类为截帧模式）、`capture_file`（vibex 类玩法：feed 视频截图，上传时作为 refImage）。

### 3.5 新玩法接入指南（通用步骤）

> 任意玩法（舞蹈 / 手势舞 / 运镜 / 对口型 / 召唤 / 触控 / 未来新功能）接入本工作流，
> 只需**修改两个玩法相关文件** + **其余阶段传参数复用**。完整接入 = 7 步：

| 步 | 做什么 | 改哪里 | 验证 |
|---|---|---|---|
| 1 | 确认 API 是否支持该玩法 | 离线 API 文档 `docs/offline-api.md`；不确定时先跑 1 条 smoke（`--limit=1`） | 拿到 `success` 结果 |
| 2 | 下载该玩法 prompt 素材 | `download_replace_test_assets.py` 顶部 `SPREADSHEET_TOKEN`/`SHEET_BY_PLAY`/`TARGETS`（或新增下载脚本） | 素材文件按 `docs/命名规则.md` §1 落到对应目录 |
| 3 | 生成测试计划 | `prepare_replace_test_plan.py`：新增素材目录常量 + `build_combos` 组合逻辑 + `prompt_text` + `output` 前缀 | `测试结果/<test>/test_plan.json` 的 `combos` 数量与玩法匹配 |
| 4 | 离线 API 生成 | **零改动**。`node runner_offline.mjs --output=<test>`，随后启动 `bash scripts/pipeline_replace.sh <test> <tag>` 边生成边评测边上传 | `results.csv` 出现 `success` 行 |
| 5 | 评审联系图 + codex 评测 | 由 `pipeline_replace.sh` 自动增量执行（联系图：`build_replace_review_sheets.mjs --test <名> --tag <玩法tag>`；评测：`build_replace_codex_assessments.py --test <名> --tag <玩法tag>`） | `评审素材/<test>_<tag>/codex_assess_progress.json` 生成评级 |
| 6 | 上传飞书 | `upload_replace_results_to_feishu.py --test-dir 测试结果/<test>`；`apply_replace_assessments_to_feishu.py --test <名> --tag <玩法tag>`（先在脚本顶部 `SHEET_BY_PLAY` 配好该玩法的目标 sheet_id） | 校验脚本通过 |
| 7 | （可选）Dashboard | **按玩法单独设计**：以 `build_replace_dashboard.py` + `替换效果Dashboard/` 为参考模板，为该玩法设计专属 Dashboard（归因维度、现象标签、样例布局随玩法差异很大，不建议硬套） | 生成 `index.html` |

**核心不变式**：
- `test_plan.json` 的 combo 字段（`feed/video_file/image_file/capture_file/prompt_text/output/play/mode/slot`）是**所有后续阶段的唯一契约**，新玩法照填即可；
- `mode` 决定 API 调用方式：`image_ref`（prompt 是图片）vs vibex 截帧（prompt 是视频 + feed 截图）；
- 召唤 / 触控等「非视频生成」功能：第 1 步先确认 API 端点与参数支持，再走同流程（详见 `docs/玩法api映射.md` §6）。

---

## 4. 端到端操作步骤

> 以下命令默认在**项目根目录**执行；脚本路径以 `scripts/xxx` 表示。

### 步骤 ①：从飞书下载素材

素材来源：飞书云表格（prompt 素材在单元格/附件中，feed 视频由 reference 列表提供）。

```bash
# 1a. 下载 prompt 图片素材（更换服装/更换角色）
python3 scripts/download_replace_test_assets.py --only-available

# 1b. 下载 reference 原视频（feed 视频）
python3 scripts/download_reference_original_videos.py

# 1c.（若有）下载 prompt 视频素材（手势舞/舞蹈）
python3 scripts/download_feishu_prompt_videos.py
```

**适配新飞书表格**：修改脚本顶部 `SPREADSHEET_TOKEN`/`URL`、`SHEET_BY_PLAY`（sheet_id + 图片列）、`TARGETS`（目标目录）即可。下载用 `lark-cli docs +media-download --token <image_token> --output <相对路径>`。

**素材归属判断（重要）**：`c.play === "更换服装" → prompt素材图片-服装`，否则 → `prompt素材图片-人物`。vibex 类玩法（运镜/对口型/手势舞/舞蹈等）的 prompt 是**视频**，且需对 feed 视频随机截一帧作为参考图。

### 步骤 ②：生成测试计划

```bash
python3 scripts/prepare_replace_test_plan.py
```

- 产出 `测试结果/<test>/test_plan.json`（顶层是**对象**，组合在 `combos` 数组；不是数组本身）。
- 组合规则：服装类 `reference × cloth` 各 200 条 + 角色类 `reference × char` 各 200 条 = 400 条。
- 文字 prompt 约定：`更换服装` = "视频中人物衣服替换成参考图中衣服"；`更换角色` = "将视频中的角色替换为参考图像中的角色"。
- **做舞蹈/手势舞等新玩法**：按 §3.5 步骤 3 修改 `prepare_replace_test_plan.py`（新增素材目录常量 + 组合生成逻辑 + prompt_text + output 前缀），其余阶段零改动。

### 步骤 ③：离线 API 生成（核心）

```bash
cd xmax-test/scripts
# 全量生成（默认 hd、批 50、并发 50）
node runner_offline.mjs --output=test4_offline --batch=50 --max-active=50

# 只跑前 10 条（冒烟验证）
node runner_offline.mjs --output=test4_offline --limit=10

# 中断后续跑（复用 COS 缓存与已完成结果）
node runner_offline.mjs --output=test4_offline --resume --skip-upload
```

**内部流程**（见 `docs/offline-api.md`）：

1. `GET /cos/sts` 获取临时凭证（TTL 约 30 分钟，脚本缓存 25 分钟自动刷新）；
2. 用 `cos-nodejs-sdk-v5` 把所有素材上传到 COS，得到公网 URL（**本地 127.0.0.1 URL 服务端不可达，必须上传**）；
3. 分批 `POST /offline-task` 提交任务（body: `prompt` + `refVideoPath` + 可选 `refImagePath` + `quality`），拿到 `data.uid`；
4. 轮询 `GET /offline-task/{uid}` 直到 `completed` / `error`；
5. 下载 `result.result_url` 到 `测试结果/<output>/`，每完成一条即写 `results.csv`（支持中断续跑）。

**关键约束**：
- 每个用户最多 **100 个 submitted+processing 任务**，必须分批（`--batch`）；
- 计费：`credits = max(floor(quality因子 × fps/24 × 计费秒), 5)`，sd=1.0 / hd=1.5，单任务最多 600 秒计费；
- 源视频 < 1 秒会被拒绝；
- 参数：`--key`（API key，默认读 `xmax-test/api_key.txt`）、`--baseUrl`（默认 `https://api.xmaxai.com/open/api/v1`）、`--quality=sd|hd`。

**vibex 类玩法适配**：`refVideoPath` = prompt 素材视频 URL，`refImagePath` = feed 视频截图 URL（需先截帧上传，参考 `docs/offline-api.md` 中截帧说明）。

> **同步流水线**：步骤③可与步骤④⑤⑥并行——启动 runner 后即可同时启动
> `nohup bash xmax-test/scripts/pipeline_replace.sh <test> <tag> &`（见 §1），
> runner 每完成一条，下游就自动跟进评测+上传，无需等待全部生成完。

### 步骤 ④：生成评审联系图（增量，可边生成边跑）

```bash
# 默认（替换玩法，测试目录 test4）——增量模式：只生成“结果已存在且联系图尚未生成”的记录
node xmax-test/scripts/build_replace_review_sheets.mjs [--limit N] [--only 2,3,5]
# 新玩法：--test 指定测试目录名，--tag 指定评审目录后缀（默认 replace）
node xmax-test/scripts/build_replace_review_sheets.mjs --test test5 --tag dance
```

- 每条记录一张 JPG：reference 原视频抽 3 帧 + prompt 图片/视频 + 结果视频抽 6 帧，横向拼接；
- 产出 `测试结果/评审素材/<test>_<tag>/row_*.jpg`（命名 `row_{row:03d}_{result_file 去扩展名}.jpg`）+ `review_index.csv`（含 `sheet,row,result_file,video_file,image_file,prompt_text,batch_file`）；
- **增量行为**：已生成的 jpg 自动跳过（可反复运行）；`review_index.csv` 为**合并模式**（追加去重，不覆盖旧行）；`--only 2,3,5` 可强制重建指定记录。

### 步骤 ⑤：codex CLI 评测（增量，可边生成边跑）

```bash
# 单次运行（评测未完成部分；支持 --limit/--offset/--dry-run）
python3 xmax-test/scripts/build_replace_codex_assessments.py
# 新玩法：
python3 xmax-test/scripts/build_replace_codex_assessments.py --test test5 --tag dance

# 守护循环（后台，直到全部评完；每轮间隔 20s；参数：目标数 测试名 玩法tag）
nohup bash xmax-test/scripts/codex_assess_loop.sh 400 test5 dance > /tmp/codex_assess_loop.out 2>&1 &
```

- 调用方式：`codex exec --skip-git-repo-check -i <image> --sandbox read-only <SYSTEM_PROMPT>`；
- 评价标准（四档）与输出 JSON 格式见 `docs/评价标准.md`；
- 进度持久化到 `评审素材/<test>_<tag>/codex_assess_progress.json`（键=row，含 rating/problem/cause），**中断可续跑**；
- ⚠️ 后台 python 命令必须加 `< /dev/null`，避免 `init_sys_streams` 崩溃（见 `codex_assess_loop.sh` 中的做法）；
- 该脚本按 progress 增量：新联系图出现即可评测，无需等待全部联系图生成完。

### 步骤 ⑥：上传结果到飞书（增量，可边生成边跑）

```bash
# 6a. 上传 A/B/C/G 列（feed 视频 / prompt 素材 / 文字 prompt / 结果视频）
python3 xmax-test/scripts/upload_replace_results_to_feishu.py --test-dir 测试结果/test4

# 6b. 写入 D/E/F 列（评级 / 问题描述 / 归因解法）——只写仍为空的行，支持评测分批到位
python3 xmax-test/scripts/apply_replace_assessments_to_feishu.py

# 6c. 回读校验（核对 A/B/C/G 是否全部就位）
python3 xmax-test/scripts/verify_replace_upload.py
```

- 列结构：**A=feed 视频（附件） / B=prompt 素材（单元格图片） / C=文字 prompt / D=效果评级 / E=问题描述 / F=归因解法 / G=结果视频（附件）**；
- 行号映射：上传进度在 `<test-dir>/feishu_upload_progress_replace.json` 的 `completed[result_file].row`；
- **增量行为**：上传按 progress 复用已 assigned 行号，只传新增文件；apply 按行号对齐（`before_by_row`），只写 D/E/F 仍为空的单元格——两者均可反复运行；
- ⚠️ 行号不连续时**必须按行号对齐**读远端数据（apply 脚本已有修复：`before_by_row` 按行号对齐，不要用 zip 配对）；
- 大文件（>20MB）走附件上传；上传间隔 0.25s 防限流。

### 步骤 ⑦（可选）：构建 Dashboard

```bash
python3 xmax-test/scripts/build_replace_dashboard.py
# 如需发布为飞书云文档（可播放媒体）：
python3 xmax-test/scripts/upload_dance_dashboard_to_feishu_doc.py
```

- 输出 `替换效果Dashboard/index.html` + `统计明细.csv` + `assets/examples/`；
- 格式要求（与原 Dashboard 对齐）：
  - 归因分析用**问题现象 × 主要归因的堆叠柱状图**（不是每个分档一张图）；
  - 演示样例按**问题现象 × 主要归因**找案例（不是每个分档都给案例）；
  - 样例里**只用** reference 原视频 / prompt 图片 / 视频生成结果三个文件，**不展示联系图**；
  - 每个现象组样例 5 个，样例素材（reference 原视频 + prompt 图片）尽量互不重复。

---

## 5. 常用参数速查

| 脚本 | 常用参数 |
|---|---|
| `runner_offline.mjs` | `--key --baseUrl --quality=sd\|hd --batch --max-active --limit --offset --output --skip-upload --resume --poll --task-timeout` |
| `pipeline_replace.sh` | `[测试名] [玩法tag]`（默认 `test4 replace`）；与 runner 并行，全部收敛后自动退出 |
| `build_replace_review_sheets.mjs` | `--limit N --only 2,3,5`（增量：跳过已生成图、index 合并） |
| `build_replace_codex_assessments.py` | `--limit N --offset N --dry-run`（增量：progress 跳过已评测） |
| `upload_replace_results_to_feishu.py` | `--test-dir --play --limit --start-row --dry-run --recheck`（增量：progress 复用行号） |
| `apply_replace_assessments_to_feishu.py` | `--test --tag --row`（只写仍为空的行） |
| `verify_replace_upload.py` | `--test-dir --sheet 更换服装\|更换角色` |
| `download_replace_test_assets.py` | `--workers N --only-available --dry-run` |
| `download_reference_original_videos.py` | `--workers N --retries N --only 8 18` |

---

## 6. 常见问题（Troubleshooting）

| 现象 | 原因与处理 |
|---|---|
| 离线 API 报 40032-40039 / 46001 / 46002 | 参数或认证错误：检查 `X-Api-Key`、`prompt` 1-1024 字符、`refVideoPath` 必须是公网 URL |
| 46018 / 46019 | 素材 URL 无法访问：确认已上传 COS 且 URL 形如 `https://xmax-nj-1256661457.cos.ap-nanjing.myqcloud.com/...` |
| 46045 / 超 100 任务 | 活跃任务超限：减小 `--batch` / `--max-active`，等待已提交任务完成 |
| 46017 信用不足 | 账户余额不足，需充值 |
| 46026 / 46027 | `quality` / `fps` 非法：quality 只能 `sd`/`hd` |
| 源视频 < 1 秒被拒 | 换用更长的 feed 视频 |
| codex 输出非 JSON / 评级不在四档 | codex 偶发跑题：重跑该条即可（脚本按 progress 续跑） |
| python 子进程崩溃 `init_sys_streams` | 后台运行 python 必须加 `< /dev/null` |
| 上传行号错位 | apply 脚本按行号对齐（`before_by_row`）；不要用 zip(entries, before) |
| lark-cli 只接受工作区内文件 | 附件路径必须是项目根下的相对路径（`./测试结果/...`） |

---

## 7. 交付物清单

```
xmax-test/
├── README.md                     # 本文件：主工作流说明
├── SKILL.md                      # Agent 技能文档（供无上下文的 agent 直接执行）
├── api_key.txt                   # 可用的 XMAX API key（离线 API）
├── docs/
│   ├── offline-api.md            # 离线 API 参考（端点/参数/计费/错误码）
│   ├── 命名规则.md               # 目录与文件命名约定
│   ├── 评价标准.md               # codex 评测四档标准与输出格式
│   └── 玩法api映射.md            # 玩法名称 → API 调用方式映射
├── scripts/                      # 参考代码（已验证可运行）
│   ├── download_replace_test_assets.py
│   ├── download_reference_original_videos.py
│   ├── download_feishu_prompt_videos.py
│   ├── prepare_replace_test_plan.py
│   ├── runner_offline.mjs        # ★ 离线生成核心（全量，可续跑）
│   ├── pipeline_replace.sh       # ★ 同步流水线守护（边生成·边评测·边上传，全增量）
│   ├── build_replace_review_sheets.mjs   # 增量：跳过已生成图、index 合并
│   ├── build_replace_codex_assessments.py
│   ├── codex_assess_loop.sh
│   ├── upload_replace_results_to_feishu.py
│   ├── apply_replace_assessments_to_feishu.py
│   ├── verify_replace_upload.py
│   ├── build_replace_dashboard.py
│   └── upload_dance_dashboard_to_feishu_doc.py
├── reference素材图片/            # ★ 默认 reference 素材（21 个编号，test1+test2 快照）
│   ├── README.md                 #   素材清单与使用说明
│   ├── reference_001.jpg ~ reference_072.jpg   # 21 张图片
│   └── reference原视频/
│       └── reference_001.mp4 ~ reference_072.mp4  # 21 个原视频
└── templates/                    # Dashboard 模板/参考（如需）
```

> **给新 agent 的提示**：如果你要为一个**新的玩法/新的飞书表格**跑流程，请优先阅读 `docs/玩法api映射.md` 与
> `docs/命名规则.md`，把脚本顶部常量（飞书 token、sheet_id、目标目录、prompt 文案、命名前缀）改为新值，
> 再按第 4 节顺序执行。**所有视觉判断必须交给 codex CLI，不要自己看图片。**
