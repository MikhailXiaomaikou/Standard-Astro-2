#!/bin/bash
set -euo pipefail
PROJECT_DIR="$(cd -- "$(dirname -- "$0")" && pwd -P)"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
unset PYTHONPATH PYTHONHOME VIRTUAL_ENV
trap 'result=$?; if [ "$result" -ne 0 ]; then echo "安装未完成，请查看上面的原因。"; fi; if [ -t 0 ]; then read -r -p "按回车键关闭此窗口…" || true; fi' EXIT
if ! command -v python3 >/dev/null 2>&1; then
  echo "请安装 Python 3 和 uv，或同时安装 Python 3.11、3.12，再重新运行安装程序。"
  exit 1
fi
python3 "$PROJECT_DIR/scripts/setup-v2.py"
