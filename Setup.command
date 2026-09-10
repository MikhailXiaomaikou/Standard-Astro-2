#!/bin/bash
set -euo pipefail
PROJECT_DIR="$(cd -- "$(dirname -- "$0")" && pwd -P)"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
unset PYTHONPATH PYTHONHOME VIRTUAL_ENV
trap 'result=$?; if [ "$result" -ne 0 ]; then echo "安装未完成，请查看上面的原因。"; fi; if [ -t 0 ]; then read -r -p "按回车键关闭此窗口…" || true; fi' EXIT
if ! command -v python3 >/dev/null 2>&1; then
  echo "需要 Python 3 才能启动安装程序。请安装 Python 3.11 后重试。"
  exit 1
fi
python3 "$PROJECT_DIR/scripts/setup-v2.py"
