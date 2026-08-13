#!/bin/bash
# ============================================================
# 边生成·边评审·边上传 同步流水线守护（参考代码）
# 循环执行（全部为增量操作，可安全反复运行）：
#   1. 联系图生成（build_replace_review_sheets.mjs，跳过已存在图、合并 index）
#   2. codex 评测（build_replace_codex_assessments.py，progress 跳过已评测）
#   3. 上传 A/B/C/G（upload_replace_results_to_feishu.py，progress 增量）
#   4. 写 D/E/F 评级（apply_replace_assessments_to_feishu.py，只写空行）
# 与 runner_offline.mjs 并行运行：生成完成多少条，下游就跟进多少条。
# 退出条件：生成进程已结束 && 联系图数 >= 成功结果数 && 评测数 >= 成功结果数
#           && 上传数 >= 成功结果数
# 用法：bash xmax-test/scripts/pipeline_replace.sh [测试名] [玩法tag]
# 示例：bash xmax-test/scripts/pipeline_replace.sh test4 replace
#       bash xmax-test/scripts/pipeline_replace.sh test5 dance
# ============================================================
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$ROOT" || exit 1

TEST_NAME="${1:-test4}"
TAG="${2:-replace}"
OUT_DIR="测试结果/评审素材/${TEST_NAME}_${TAG}"
TEST_DIR="测试结果/${TEST_NAME}"
COUNT_FILE="${OUT_DIR}/codex_assess_progress.json"
UPLOAD_PROG="${TEST_DIR}/feishu_upload_progress_replace.json"

mkdir -p "$OUT_DIR"

while true; do
  echo "[$(date '+%H:%M:%S')] === ① 联系图(增量) ==="
  node "$SCRIPT_DIR/build_replace_review_sheets.mjs" --test "$TEST_NAME" --tag "$TAG" < /dev/null

  echo "[$(date '+%H:%M:%S')] === ② codex 评测(增量) ==="
  python3 "$SCRIPT_DIR/build_replace_codex_assessments.py" --test "$TEST_NAME" --tag "$TAG" < /dev/null

  echo "[$(date '+%H:%M:%S')] === ③ 上传 A/B/C/G(增量) ==="
  python3 "$SCRIPT_DIR/upload_replace_results_to_feishu.py" --test-dir "$TEST_DIR" < /dev/null

  if [ -f "$COUNT_FILE" ] && [ -f "$UPLOAD_PROG" ]; then
    echo "[$(date '+%H:%M:%S')] === ④ 写 D/E/F 评级(增量) ==="
    python3 "$SCRIPT_DIR/apply_replace_assessments_to_feishu.py" --test "$TEST_NAME" --tag "$TAG" < /dev/null
  else
    echo "[$(date '+%H:%M:%S')] ④ 跳过（评测/上传进度文件未就绪）"
  fi

  # ---- 统计 ----
  SUCCESS=$(python3 -c "
import csv
try:
    rows = [r for r in csv.DictReader(open('$TEST_DIR/results.csv', encoding='utf-8-sig')) if r.get('status') == 'success']
    print(len(rows))
except Exception:
    print(0)" 2>/dev/null)
  IMAGES=$(ls "$OUT_DIR"/row_*.jpg 2>/dev/null | wc -l | tr -d ' ')
  ASSESS=$(python3 -c "import json; print(len(json.load(open('$COUNT_FILE'))))" 2>/dev/null || echo 0)
  UPLOADED=$(python3 -c "import json; d=json.load(open('$UPLOAD_PROG')); print(len(d.get('completed', {})))" 2>/dev/null || echo 0)
  RUNNING=$(pgrep -f "runner_.*offline" >/dev/null 2>&1 && echo 1 || echo 0)

  echo "[$(date '+%H:%M:%S')] 进度: 成功=${SUCCESS} 图=${IMAGES} 评测=${ASSESS} 上传=${UPLOADED} | 生成进程运行中=${RUNNING}"

  if [ "$RUNNING" = "0" ] && [ "${SUCCESS:-0}" -gt 0 ] \
     && [ "${IMAGES:-0}" -ge "$SUCCESS" ] \
     && [ "${ASSESS:-0}" -ge "$SUCCESS" ] \
     && [ "${UPLOADED:-0}" -ge "$SUCCESS" ]; then
    echo "[$(date '+%H:%M:%S')] 全部收敛完成，流水线退出"
    break
  fi
  echo "[$(date '+%H:%M:%S')] 等待 60 秒后继续..."
  sleep 60
done
