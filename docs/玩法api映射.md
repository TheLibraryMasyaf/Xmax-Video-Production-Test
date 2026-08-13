# 玩法 → API 调用方式映射

> 根据「玩法名称 + 文字 prompt」决定离线 API 的调用参数（`refVideoPath` / `refImagePath` / `prompt`）。
> 参考来源：`玩法统计说明.md`（15 种玩法表）。
> **本文档描述的是「玩法相关的唯一知识」**：工作流其余阶段（生成/评测/上传/Dashboard）与玩法无关，
> 只消费 test_plan.json 里 combo 的 `mode`/`slot`/`capture_file`/`prompt_text` 等字段。

## 1. 玩法总表（15 种）

| 玩法 | 类别 | 需要测试 | 素材形态 |
|---|---|---|---|
| 换装 | 图片 ref 类 | ✅ | prompt=服装图片 |
| 换身材 | 图片 ref 类 | ✅ | prompt=身材图片 |
| 换人 | 图片 ref 类 | ✅ | prompt=人物图片 |
| 换舞资 | 图片 ref 类 | ✅ | prompt=舞姿参考图 |
| 换舞姿 | 图片 ref 类 | ✅ | prompt=舞姿参考图 |
| 运镜 | vibex 类 | ✅ | prompt=运镜视频 |
| 对口型 | vibex 类 | ✅ | prompt=对口型视频 |
| 手势舞 | vibex 类 | ✅ | prompt=手势舞视频 |
| 换角色 | 图片 ref 类 | ✅ | prompt=角色图片 |
| 召唤 | - | ❌ 不用测试 | - |
| 触控 | - | ❌ 不用测试 | - |
| 舞蹈（全身） | vibex 类 | ✅ | prompt=舞蹈视频 |
| 舞蹈 | vibex 类 | ✅ | prompt=舞蹈视频 |
| 换动作 | vibex 类 | ✅ | prompt=动作视频 |
| 搞怪 | vibex 类 | ✅ | prompt=搞怪视频 |

**关键结论**：所有调用 vibex 的功能，由于涉及原视频的选帧逻辑，可以先**随机在原视频中截一张图**作为代替（参考图）。

## 2. 两类调用方式（离线 API）

### A. 图片 ref 类（换装/换身材/换人/换舞资/换舞姿/换角色）

```json
{
  "prompt": "<文字prompt>",
  "refVideoPath": "<feed视频COS URL>",
  "refImagePath": "<prompt素材图片COS URL>",
  "quality": "hd"
}
```

| 玩法 | 文字 prompt 约定（示例） |
|---|---|
| 更换服装 | 视频中人物衣服替换成参考图中衣服 |
| 更换角色 | 将视频中的角色替换为参考图像中的角色 |
| 换身材 | 将视频中人物身材调整为参考图中的身材 |
| 换人 | 将视频中的人物替换为参考图中的人物 |
| 换舞资 / 换舞姿 | 让视频中的人物参考图中舞姿动作 |
| 运镜 | 让视频画面跟随参考视频的运镜方式 |
| 对口型 | 让视频中人物按参考视频对口型 |
| 手势舞 | 让视频中人物按参考视频做手势动作 |
| 舞蹈（全身）/ 舞蹈 | 让视频中人物按参考视频跳对应的舞蹈 |
| 换动作 | 让视频中人物按参考视频做对应动作 |
| 搞怪 | 让视频中人物按参考视频做搞怪效果 |

> 以上 prompt 为可复用的起始模板；实际按 `玩法统计说明.md` 中该玩法的描述微调。

### B. vibex 类（运镜/对口型/手势舞/舞蹈(全身)/舞蹈/换动作/搞怪）

```json
{
  "prompt": "<文字prompt>",
  "refVideoPath": "<prompt素材视频COS URL>",
  "refImagePath": "<feed视频截图COS URL>",
  "quality": "hd"
}
```

- feed 视频需**先随机截一帧**作为 `refImagePath`（`capture_file` 字段）；
- prompt 素材是**视频**（`refVideoPath`）。

## 3. test_plan 中 combo 的 mode / slot 约定

| mode | 说明 | slot 示例 |
|---|---|---|
| `image_ref` | 图片参考模式（换装/换角色） | cloth=1, char=2 |
| vibex 截帧模式 | 视频+截帧参考（运镜/手势舞/舞蹈等） | 按玩法扩展 |

## 4. 新玩法接入步骤（操作手册）

> 前提：先确定玩法类别（图片 ref 类 or vibex 类，见 §1 / §5 口诀）。
> 以下步骤只涉及**两个玩法相关文件**（计划生成 + 素材下载），其余阶段零改动。

1. **素材下载**（`download_replace_test_assets.py` 或新增脚本）：
   - 顶部 `SPREADSHEET_TOKEN` / `URL`：目标飞书表格；
   - `SHEET_BY_PLAY` / `TARGETS`：该玩法 sheet_id → 素材列（图片 or 视频）→ 目标目录（如 `prompt素材视频-手势舞/`）；
   - 视频类素材若需抽帧（vibex）：在计划生成时给 combo 加 `capture_file`（feed 视频截图，随机一帧，可用 ffmpeg：`ffmpeg -y -ss <随机秒> -i <feed.mp4> -frames:v 1 <capture.jpg>`）。
2. **计划生成**（`prepare_replace_test_plan.py`）：
   - 新增素材目录常量（如 `GESTURE_DIR = ROOT / "prompt素材视频-手势舞"`）；
   - 在 `build_combos`（或新增对应函数）里加组合生成逻辑：`slot`（玩法槽位）、`play`（玩法名）、`mode`（`image_ref` 或 vibex 截帧模式）、`prompt_text`、`output`（`ref{NNN}_{新前缀}{NNN}.mp4`，前缀注册见 `docs/命名规则.md` §2）；
   - vibex 类给 combo 加 `capture_file` 字段。
3. **生成**：`runner_offline.mjs` 已支持 `capture_file` 上传与 `refImagePath` 提交，**无需改 runner**；
   直接 `node runner_offline.mjs --output=<test>_offline --limit=1` 冒烟验证。
4. **评审/评测**：`build_replace_review_sheets.mjs --test <名> --tag <玩法tag>`、`build_replace_codex_assessments.py --test <名> --tag <玩法tag>`，零改动。
5. **上传飞书**：在 `upload_replace_results_to_feishu.py` 与 `apply_replace_assessments_to_feishu.py` 顶部的 `SHEET_BY_PLAY`
   增加该玩法 → sheet_id 映射（若分 sheet）；`apply` 传 `--test/--tag`。
6. **Dashboard**（可选）：**按玩法单独设计**——以 `build_replace_dashboard.py` + 根目录 `替换效果Dashboard/` 为参考模板，
   为该玩法设计专属 Dashboard（现象标签、归因分类、样例布局随玩法差异很大，不建议硬套；若玩法与替换类同构可复制脚本改标题/分组复用）。

## 5. 快速判断口诀

```
玩法需要"把 A 变成 B 的样子"（换装/换人/换身材/换舞姿/换角色）
  → 图片 ref 类：refVideo=feed视频, refImage=prompt图片

玩法是"让视频跟随某段示范/运镜/口型/动作"
  → vibex 类：refVideo=prompt素材视频, refImage=feed视频截图
```

## 6. 特殊玩法（召唤 / 触控 / 未来新功能）

- **当前结论**（来自 `玩法统计说明.md`）：召唤、触控 **不需要测试**，未接入本工作流。
- **若未来需要测试**：
  1. 先确认离线 API 是否提供对应端点/参数（对照 `docs/offline-api.md` 的任务字段；
     可先用 curl 提交 1 条手写 body 验证，确认服务端接受后才改计划生成脚本）；
  2. 这类玩法若不属于「图生视频/视频生视频」形态，可能需要在 runner 侧扩展任务 body（在 `runner_offline.mjs` 的 `submitTask` 附近加字段透传）；
  3. 其余阶段（评测/上传/Dashboard）依然复用，只需保证 `results.csv` 行结构与 `review_index.csv` 存在。
- **未知玩法兜底原则**：先按 §5 口诀判断类别 → 按 §4 步骤接入 → 用 `--limit=1` smoke 验证 API 是否接受，失败则回到第 1 步确认 API 能力，不要硬套。
