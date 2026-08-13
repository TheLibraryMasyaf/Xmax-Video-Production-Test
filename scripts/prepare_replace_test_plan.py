#!/usr/bin/env python3
"""构建"替换玩法测试"生成计划: reference原视频 x prompt服装/人物素材。

- reference视频: reference素材图片/reference原视频/reference_001..072.mp4
- 服装素材: prompt素材图片-服装/cloth_rowXXX.jpg (可用)
- 角色素材: prompt素材图片-人物/char_rowXXX.jpg (可用)
- 组合: 服装 ~200 条 + 角色 ~200 条, 素材随机(可重复), 固定随机种子可复现
- 命名: ref002_cloth007.mp4 / ref005_char010.mp4
输出: 测试结果/test4/test_plan.json
"""

from __future__ import annotations

import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent.parent
REF_DIR = ROOT / "reference素材图片" / "reference原视频"
CLOTH_DIR = ROOT / "prompt素材图片-服装"
CHAR_DIR = ROOT / "prompt素材图片-人物"
TEST_DIR = ROOT / "测试结果" / "test4"

CLOTH_PROMPT = "视频中人物衣服替换成参考图中衣服"
CHAR_PROMPT = "将视频中的角色替换为参考图像中的角色"

SEED = 20260803
CLOTH_TARGET = 200
CHAR_TARGET = 200


def list_files(directory: Path, suffix: str) -> list[str]:
    if not directory.is_dir():
        return []
    return sorted(
        name for name in directory.iterdir() if name.is_file() and name.name.endswith(suffix)
    ).__class__(  # keep plain list
        str(p.name) for p in directory.glob(f"*{suffix}")
    )


def build_combos(ref_files: list[str], asset_files: list[str], prompt: str, target: int, kind: str) -> list[dict]:
    """每个组合: 随机 ref + 随机素材, 尽量让素材轮转均匀。kind: cloth|char"""
    combos: list[dict] = []
    rng = random.Random(SEED)
    # 预洗牌素材池, 轮转使用保证覆盖
    assets = list(asset_files)
    rng.shuffle(assets)
    for index in range(target):
        ref = ref_files[index % len(ref_files)]
        asset = assets[index % len(assets)]
        ref_num = int(ref.replace("reference_", "").replace(".mp4", ""))
        asset_stem = Path(asset).stem  # 形如 cloth_row007 / char_row010
        prefix = asset_stem.split("_row", 1)[0]  # cloth / char
        asset_num = int(asset_stem.rsplit("_row", 1)[1])
        combos.append(
            {
                "feed": ref,
                "slot": 1 if kind == "cloth" else 2,
                "play": "更换服装" if kind == "cloth" else "更换角色",
                "mode": "image_ref",
                "video_file": ref,
                "image_file": asset,
                "capture_file": None,
                "prompt_text": prompt,
                "output": f"ref{ref_num:03d}_{prefix}{asset_num:03d}.mp4",
            }
        )
    return combos


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ref_files = sorted(str(p.name) for p in REF_DIR.glob("reference_*.mp4"))
    cloth_files = sorted(str(p.name) for p in CLOTH_DIR.glob("cloth_row*.jpg"))
    char_files = sorted(str(p.name) for p in CHAR_DIR.glob("char_row*.jpg"))
    print(f"reference视频: {len(ref_files)}")
    print(f"服装素材: {len(cloth_files)}")
    print(f"角色素材: {len(char_files)}")
    if not ref_files or not cloth_files or not char_files:
        print("素材缺失, 中止")
        return 1

    cloth_combos = build_combos(ref_files, cloth_files, CLOTH_PROMPT, CLOTH_TARGET, "cloth")
    char_combos = build_combos(ref_files, char_files, CHAR_PROMPT, CHAR_TARGET, "char")

    # 输出名去重(同一 ref+素材 组合只保留一次)
    seen: set[str] = set()
    unique_cloth = []
    for combo in cloth_combos:
        if combo["output"] not in seen:
            seen.add(combo["output"])
            unique_cloth.append(combo)
    unique_char = []
    for combo in char_combos:
        if combo["output"] not in seen:
            seen.add(combo["output"])
            unique_char.append(combo)

    combos = unique_cloth + unique_char
    print(f"服装组合(去重后): {len(unique_cloth)}")
    print(f"角色组合(去重后): {len(unique_char)}")
    print(f"总组合: {len(combos)}")

    TEST_DIR.mkdir(parents=True, exist_ok=True)
    plan = {
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "model": "x2.0",
        "note": "替换玩法测试: reference原视频替换为prompt服装/人物素材",
        "combos": combos,
    }
    out = TEST_DIR / "test_plan.json"
    out.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"计划已写入: {out}")
    print("样例:")
    for combo in combos[:3] + combos[CLOTH_TARGET:CLOTH_TARGET + 3]:
        print(f"  {combo['output']} <- {combo['video_file']} + {combo['image_file']} [{combo['play']}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
