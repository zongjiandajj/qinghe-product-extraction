#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
port=${PORT:-18764}
command -v lsof >/dev/null || { echo "未找到 lsof，请在启动终端按 Ctrl+C"; exit 1; }
for pid in $(lsof -nP -iTCP:"$port" -sTCP:LISTEN -t || true); do
  if [ "$(lsof -a -p "$pid" -d cwd -Fn | sed -n 's/^n//p')" = "$(pwd -P)" ] &&
     ps -p "$pid" -o command= | grep -Fq -- "-m uvicorn app.main:app --host 127.0.0.1 --port $port --workers 1"; then
    kill -TERM "$pid"
    echo "已请求停止工作台，当前抽取完成后退出。"
    exit 0
  fi
done
echo "未找到本目录启动的工作台。"
