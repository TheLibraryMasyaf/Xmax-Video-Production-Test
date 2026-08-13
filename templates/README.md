# templates 目录说明

本目录用于存放可选的 Dashboard 模板 / 参考文件。

当前版本中，Dashboard 的构建由 `scripts/build_replace_dashboard.py` 直接生成（含内嵌 HTML 模板与 CSS），
**无需额外模板文件**。若需定制样式或新增 Dashboard 形态，可在此放置：

- `index.html.template`：Dashboard 页面模板（参考 `替换效果Dashboard/index.html` 的 `const DATA = {...}` 结构）
- `统计明细.csv.example`：统计输出格式示例

## 现有 Dashboard 参考

- 舞蹈效果 Dashboard（原版格式）：项目根 `舞蹈效果Dashboard/index.html`（由 `code/build_dance_quality_dashboard.py` 构建）
- 替换效果 Dashboard：项目根 `替换效果Dashboard/index.html`（由 `xmax-test/scripts/build_replace_dashboard.py` 构建）

## Dashboard 格式约定（必须遵守）

1. **归因分析**：用「问题现象 × 主要归因」的**堆叠柱状图**，不是每个分档一张图；
2. **演示样例**：按「问题现象 × 主要归因」找案例，**不是每个分档都给案例**；
3. **样例素材**：只用 reference 原视频 / prompt 图片 / 视频生成结果 三个文件，**不展示联系图**；
4. 每个现象组样例 5 个，样例素材（reference 原视频 + prompt 图片）尽量互不重复。
