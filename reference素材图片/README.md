# 默认 reference 素材（test1 + test2 快照）

> 本目录是「测试结果/test1 + 测试结果/test2」所用 reference 素材的**合并快照**，
> 作为之后测试的**默认素材集**。与项目根目录 `reference素材图片/` 保持**同构目录结构**，
> 可直接作为后续测试的 feed 视频与 reference 图片来源。

## 目录结构（与项目根一致）

```
xmax-test/reference素材图片/
├── reference_001.jpg ~ reference_072.jpg   # reference 图片（21 张）
└── reference原视频/
    └── reference_001.mp4 ~ reference_072.mp4  # reference 原视频（feed 视频，21 个）
```

## 素材清单（21 个编号，test1 与 test2 并集）

| 来源 | 编号 |
|---|---|
| test1（手势舞） | 008, 016, 018, 036, 038, 039, 040, 043, 056, 072 |
| test2（舞蹈+手势舞） | 001, 020, 022, 026, 034, 041, 050, 062, 063, 065, 069 |

**并集（21 个）**：001, 008, 016, 018, 020, 022, 026, 034, 036, 038, 039, 040, 041, 043, 050, 056, 062, 063, 065, 069, 072

> 全量 reference 素材（72 个）仍在项目根 `reference素材图片/`；本目录仅保留 test1/test2 验证过的子集作为默认起点。

## 命名约定

- 图片：`reference_{NNN:03d}.jpg`（如 `reference_008.jpg`）
- 原视频：`reference_{NNN:03d}.mp4`（如 `reference_008.mp4`）
- 编号三位补零；详情见 `../docs/命名规则.md` §1。

## 使用方式

- 作为 feed 视频 / reference 图片来源时，直接用这些文件（或复制到项目根对应目录）。
- 若脚本的素材目录常量指向项目根（如 `ROOT / "reference素材图片"`），
  把本目录内容合并到项目根即可，命名不变、脚本零改动。
