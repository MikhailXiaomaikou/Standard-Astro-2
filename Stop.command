#!/bin/bash
set -euo pipefail
PROJECT_DIR="$(cd -- "$(dirname -- "$0")" && pwd -P)"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
unset PYTHONPATH PYTHONHOME VIRTUAL_ENV
trap 'result=$?; if [ "$result" -ne 0 ]; then echo "停止未完成，请查看上面的原因。"; fi; if [ -t 0 ]; then read -r -p "按回车键关闭此窗口…" || true; fi' EXIT
if [ ! -x "$PROJECT_DIR/backend/venv/bin/python" ]; then
  echo "此项目的 Python 环境不存在，无法验证服务进程的归属；未停止任何进程。"
  exit 1
fi
"$PROJECT_DIR/backend/venv/bin/python" "$PROJECT_DIR/scripts/dev-v2.py" stop
