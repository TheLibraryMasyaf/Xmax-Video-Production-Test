---
name: xmax-test
description: 端到端执行 XMAX 视频生成测试工作流：飞书素材下载 → 测试计划生成 → 离线 API 批量生成 → codex CLI 四档评测 → 飞书结果上传 →（可选）Dashboard。当用户要求"跑 XMAX 测试"、"生成测试结果"、"评测生成视频"、"上传结果到飞书"、"构建评测 Dashboard"或提到 feed 视频/prompt 素材/玩法 API/离线任务/评级归因时使用。
appliesTo: workspace
---

# XMAX 视频生成测试工作流（SKILL）

## 何时使用

- 用户要求根据指定素材跑一轮视频生成测试（换装/换角色/换舞姿/运镜/对口型/手势舞/舞蹈等玩法）。
- 用户要求把生成结果上传到飞书表格并给出评级、问题描述、归因解法。
- 用户要求生成评测 Dashboard。

## 核心约束（必须遵守）

1. **所有视觉判断走 codex CLI**：素材图片、生成视频、评审联系图的好坏判断一律由
   `codex exec --skip-git-repo-check -i <image> --sandbox read-only <SYSTEM_PROMPT>` 完成。
   **助手（你）不得直接查看图片/视频来下结论。**
2. **离线 API 必须用公网 URL 素材**：本地文件路径（如 `127.0.0.1`）服务端不可达，必须先上传 COS。
3. **分批提交任务**：每用户最多 100 个 submitted+processing 任务，默认 `--batch=50 --max-active=50`。
4. **后台运行 python 必须加 `< /dev/null`**，否则可能崩溃（`init_sys_streams`）。
5. **test_plan.json 是对象**（顶层有 `createdAt/model/note/combos`），组合在 `combos` 数组里，不是数组本身。
6. **工作流与玩法无关**：脚本名里的 `_replace` 只是首个落地玩法（更换服装/更换角色）的命名，不代表只能做替换测试。
   runner（离线生成）/ codex 评测 / 飞书上传 / Dashboard 全部只消费 `test_plan.json` + `results.csv` + `review_index.csv`，
   做舞蹈 / 手势舞 / 运镜 / 召唤等新玩法时：仅需扩展「素材下载 + 计划生成」两个玩法相关脚本，
   其余阶段传 `--test <名> --tag <玩法tag>` 复用即可（详见 README §3.5 与下方「新玩法接入检查清单」）。
7. **默认同步流水线**：离线生成（runner）全量跑的同时，下游「联系图 → codex 评测 → 飞书上传」以**增量**方式
   并行跟随——生成完成多少条，评审/评测/上传就跟进多少条，**不需要等全部生成完再评测**。
   增量机制：联系图跳过已存在图且 index 合并；评测 progress 跳过已评测；上传 progress 复用行号；D/E/F 只写空行。
   启动方式：runner 后台跑 + `bash xmax-test/scripts/pipeline_replace.sh <test> <tag>` 后台跑（详见 README §1）。

## 输入（用户提供或按需确认）

| 输入 | 说明 | 默认来源 |
|---|---|---|
| 素材来源飞书表格 | prompt 素材所在表格 URL/token | 脚本顶部常量 |
| 玩法清单 | 15 种玩法见 `docs/玩法api映射.md` | 按用户要求 |
| 测试规模 | 组合数（如 400=200服装+200角色） | 按用户要求 |
| 目标飞书表格 | 结果上传位置（A=feed、B=prompt、C=文字、D/E/F=评级/问题/归因、G=结果） | 按用户要求 |
| API key | 离线 API 密钥 | `xmax-test/api_key.txt` |

## 执行流程（按序执行）

### Phase 0：准备

```bash
# 确认环境
node --version && lark-cli version
cd /Users/masyaf/Work/舞蹈BadCase问题汇总/xmax-test/scripts
# 若缺少依赖
npm install cos-nodejs-sdk-v5 playwright-core
```

### Phase 1：下载素材（从飞书）

```bash
cd /Users/masyaf/Work/舞蹈BadCase问题汇总
python3 xmax-test/scripts/download_replace_test_assets.py --only-available
python3 xmax-test/scripts/download_reference_original_videos.py
python3 xmax-test/scripts/download_feishu_prompt_videos.py
```

- 若目标飞书表格不同，先改脚本顶部 `SPREADSHEET_TOKEN` / `URL` / `SHEET_BY_PLAY` / `TARGETS`。
- 下载后确认素材文件数 > 0，命名符合 `reference_NNN.mp4` / `cloth_rowNNN.jpg` / `char_rowNNN.jpg`。

### Phase 2：生成测试计划

```bash
python3 xmax-test/scripts/prepare_replace_test_plan.py
```

- 确认 `测试结果/<test>/test_plan.json` 的 `combos` 数量与玩法匹配。
- **新玩法**（舞蹈/手势舞/运镜等）：按 README §3.5 逐步扩展 `prepare_replace_test_plan.py`——
  新增素材目录常量、`build_combos` 组合逻辑、`prompt_text`、`output` 命名前缀（`ref{NNN}_{玩法前缀}{NNN}.mp4`，前缀注册见 `docs/命名规则.md` §2）；
  vibex 类还需给 combo 加 `capture_file`（feed 视频截图）。
- 完成后跑 §3.5 的验证项，确认 `combos` 的 `mode`/`slot`/`output` 与玩法匹配。

### Phase 3：离线 API 生成（与 Phase 4-6 并行）

```bash
cd /Users/masyaf/Work/舞蹈BadCase问题汇总/xmax-test/scripts
# 全量生成（后台），同时启动 pipeline_replace.sh 即可边生成边评测边上传
nohup node runner_offline.mjs --output=test4 --batch=50 --max-active=50 > /tmp/replace_gen.log 2>&1 &
nohup bash xmax-test/scripts/pipeline_replace.sh test4 replace > /tmp/replace_pipeline.log 2>&1 &
```

- 先小批量冒烟：`node runner_offline.mjs --output=test4 --limit=3`。
- 中断续跑：`--resume --skip-upload`（复用 COS 缓存 `offline_upload_cache.json` 与已完成结果）。
- 结果写 `测试结果/<test>/results.csv`，字段含 `result_file/feed_file/slot/play/mode/video_file/image_file/capture_file/prompt_text/status/task_uid/quality/charge_points/billable_seconds`。
- **vibex 类玩法**（运镜/对口型/手势舞/舞蹈(全身)/舞蹈/换动作/搞怪）：feed 视频需**截一帧作为 refImage** 上传（随机一帧即可，涉及原视频选帧逻辑），`refVideoPath` 用 prompt 素材视频。实现方式：
  1. 对每个 feed 视频截一帧（可用 ffmpeg：`ffmpeg -y -ss <随机秒> -i <feed.mp4> -frames:v 1 <capture.jpg>`），命名 `reference_{NNN}_capture.jpg`；
  2. 生成 test_plan 时给 combo 加 `capture_file` 字段（指向截图文件名），runner 上传时自动把截图传 COS 并作为 `refImagePath` 提交（`runner_offline.mjs` 已支持 `capture_file`）。

### Phase 4-6：同步流水线（联系图 → 评测 → 上传，增量跟随生成）

> 三个环节全部**增量幂等**，可反复运行；推荐直接用 `pipeline_replace.sh` 守护（每 60 秒轮询一轮，
> 生成结束 && 图/评测/上传数 ≥ 成功结果数 时自动退出）。也可手动分步执行：

```bash
cd /Users/masyaf/Work/舞蹈BadCase问题汇总
# Phase 4 联系图（增量：跳过已存在图、index 合并）
node xmax-test/scripts/build_replace_review_sheets.mjs --test test5 --tag dance
# Phase 5 评测（增量：progress 跳过已评测）
python3 xmax-test/scripts/build_replace_codex_assessments.py --test test5 --tag dance
# Phase 6 上传（增量：progress 复用行号；D/E/F 只写空行）
python3 xmax-test/scripts/upload_replace_results_to_feishu.py --test-dir 测试结果/test5
python3 xmax-test/scripts/apply_replace_assessments_to_feishu.py --test test5 --tag dance
python3 xmax-test/scripts/verify_replace_upload.py --test-dir 测试结果/test5
```

- **联系图**：输出 `测试结果/评审素材/<test>_<tag>/row_*.jpg` + `review_index.csv`（默认 `<test>=test4, <tag>=replace`）。每张联系图布局固定：左侧 PROMPT 素材 → 中间 REFERENCE 抽帧(3帧) → 右侧 RESULT 抽帧(6帧)。增量模式只处理「结果已存在且图未生成」的记录；`--only 2,3,5` 可强制重建。
- **评测**：四档评级标准见 `docs/评价标准.md`（优秀/良好/合格/不合格）。codex 输出必须是 JSON：`{"rating":"...","problem":"...","cause":"..."}`，其余文字丢弃。进度持久化 `codex_assess_progress.json`，可中断续跑；失败条目自动在下一轮重跑。后台跑单条评测也可用 `codex_assess_loop.sh`：`nohup bash xmax-test/scripts/codex_assess_loop.sh 400 test5 dance &`（参数：目标数 测试名 玩法tag，评测数达成后退出）。
- **上传**：列结构 A=feed 视频(附件) / B=prompt 素材(图片) / C=文字 prompt / D=评级 / E=问题 / F=归因 / G=结果视频(附件)。上传进度 `<test-dir>/feishu_upload_progress_replace.json` 的 `completed[result_file].row` 是行号映射。若目标飞书表格不同，改脚本顶部 `SPREADSHEET_TOKEN`、`SHEET_BY_PLAY`、`BOOK_URL`（**新玩法必须在这里新增 sheet_id 映射**）。校验通过标准：两 sheet 均 `ok:true, issue_count:0`。

### Phase 7（可选）：Dashboard

```bash
python3 xmax-test/scripts/build_replace_dashboard.py   # 生成"替换效果Dashboard"（更换服装/更换角色示例）
# 如需发布为飞书云文档：
python3 xmax-test/scripts/upload_dance_dashboard_to_feishu_doc.py
```

- **Dashboard 是玩法相关的**：不同玩法的归因维度、现象标签、样例布局差异很大，`build_replace_dashboard.py` 是「更换服装/更换角色」的参考模板——新玩法建议以它为蓝本**单独设计**专属 Dashboard，而不是简单改参数复用。
- 若新玩法与替换类同构（同样的现象×归因堆叠 + 三素材样例），可复制脚本改标题/玩法分组后复用。

## 新玩法接入检查清单（做舞蹈/手势舞/召唤等前过一遍）

1. **API 支持**：该玩法是图片 ref 类还是 vibex 类（`docs/玩法api映射.md` §1）；召唤/触控等先确认端点支持，跑 1 条 smoke（`--limit=1`）验证。
2. **素材**：prompt 素材是否已下载到约定目录（`docs/命名规则.md` §1）；feed 视频齐备；vibex 类需能对 feed 抽帧。
3. **计划**：`prepare_replace_test_plan.py` 已产出该玩法的 `combos`，`mode` 正确（image_ref / vibex 截帧），`output` 用新前缀。
4. **生成+流水线**：`runner_offline.mjs --output=<test> --batch=50 --max-active=50` 无需改动即跑通，`results.csv` 有 `success`；启动 runner 后同时起 `pipeline_replace.sh <test> <tag>`（或手动分步跑 Phase 4-6），边生成边评测边上传。
5. **评审**：联系图 + codex 评测用 `--test <名> --tag <玩法tag>`，`codex_assess_progress.json` 有评级（增量推进，无需等全部生成完）。
6. **上传**：`SHEET_BY_PLAY` 已配新玩法 sheet_id；`apply` 用 `--test/--tag`；校验通过。
7. **Dashboard**（可选）：以 `build_replace_dashboard.py` 为模板**按玩法单独设计**（现象/归因/布局随玩法不同，不硬套）；发布走 `upload_dance_dashboard_to_feishu_doc.py`。

## 输出交付

完成以上流程后向用户汇报：

1. **测试规模**：计划组合数、实际成功/失败数（`results.csv`）。
2. **评级分布**：优秀/良好/合格/不合格 各多少（来自 `codex_assess_progress.json`）。
3. **上传结果**：飞书表格链接、上传行数、校验结果。
4. **产物位置**：结果视频目录、评审素材目录、Dashboard 路径。
5. **异常说明**：失败任务数及原因（`results.csv` 的 error 列）。

## 错误速查

| 错误 | 处理 |
|---|---|
| `46017 信用不足` | 告知用户账户余额不足 |
| `46045` / 超 100 任务 | 减 `--batch`/`--max-active` |
| `46018/46019 URL 不可达` | 素材必须上传 COS 得公网 URL |
| codex 输出非 JSON | 重跑该条（progress 机制自动续） |
| python 后台崩溃 | 命令加 `< /dev/null` |
| 行号错位 | apply 脚本按行号对齐，勿用 zip 配对 |
