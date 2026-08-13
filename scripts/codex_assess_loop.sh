#!/bin/bash
# codex 评测循环(含 < /dev/null 防护,避免 init_sys_streams 崩溃)
# 退出条件: progress 数量 >= 目标数
# 用法: bash xmax-test/scripts/codex_assess_loop.sh [目标数] [测试目录] [玩法tag]
# 示例: bash xmax-test/scripts/codex_assess_loop.sh 400 test4 replace
#       bash xmax-test/scripts/codex_assess_loop.sh 200 test5 dance
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$ROOT" || exit 1

TARGET_COUNT="${1:-400}"
TEST_NAME="${2:-test4}"
TAG="${3:-replace}"
COUNT_FILE="测试结果/评审素材/${TEST_NAME}_${TAG}/codex_assess_progress.json"

while true; do
    python3 -c "
import json
try:
    p = json.load(open('$COUNT_FILE'))
    print(len(p))
except Exception as e:
    print(0)
" > /tmp/codex_assess_count.txt 2>/dev/null
    COUNT=$(cat /tmp/codex_assess_count.txt)
    echo "[$(date '+%H:%M:%S')] 当前评测: $COUNT/$TARGET_COUNT ($TEST_NAME/$TAG)"
    if [ "$COUNT" -ge "$TARGET_COUNT" ]; then
        echo "评测全部完成,退出循环"
        break
    fi
    python3 "xmax-test/scripts/build_replace_codex_assessments.py" --test "$TEST_NAME" --tag "$TAG" < /dev/null >> /tmp/codex_assess_loop.log 2>&1
    sleep 20
done
