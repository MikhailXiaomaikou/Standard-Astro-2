#!/bin/bash
set -euo pipefail
PROJECT_DIR="$(cd -- "$(dirname -- "$0")" && pwd -P)"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
unset PYTHONPATH PYTHONHOME VIRTUAL_ENV
trap 'result=$?; if [ "$result" -ne 0 ]; then echo "启动未完成，请查看上面的原因。"; fi; if [ -t 0 ]; then read -r -p "按回车键关闭此窗口…" || true; fi' EXIT
if [ ! -x "$PROJECT_DIR/backend/venv/bin/python" ]; then
  echo "请先双击 Setup.command 安装此项目的运行环境。"
  exit 1
fi
"$PROJECT_DIR/backend/venv/bin/python" "$PROJECT_DIR/scripts/dev-v2.py" start
echo "关闭此窗口不会停止服务；使用 Stop.command 停止。"
if [ "$(uname -s)" = Darwin ] && [ -x /usr/bin/open ]; then
  /usr/bin/open "http://127.0.0.1:5220"
else
  echo "请在浏览器打开 http://127.0.0.1:5220"
fi
