#!/bin/zsh
unsetopt BGNICE
cd -- "${0:A:h}" || exit 1
if curl --silent --fail --max-time 1 http://127.0.0.1:8013/api/sample >/dev/null; then
  open http://127.0.0.1:8013
  exit $?
fi
if ! command -v python3 >/dev/null; then
  print 'Cần Python 3.10 trở lên để chạy NV13.'
  read -k 1
  exit 1
fi
if ! curl --silent --fail --max-time 2 http://127.0.0.1:11434/api/version >/dev/null; then
  open -a Ollama 2>/dev/null || print 'Hãy mở Ollama trước khi tạo báo cáo.'
fi
python3 app.py &
server_pid=$!
trap 'kill "$server_pid" 2>/dev/null' EXIT
trap 'exit 130' INT TERM
for i in {1..25}; do
  if ! kill -0 "$server_pid" 2>/dev/null; then
    wait "$server_pid"
    exit $?
  fi
  if curl --silent --fail --max-time 1 http://127.0.0.1:8013/api/sample >/dev/null; then
    open http://127.0.0.1:8013
    break
  fi
  sleep 0.2
done
wait "$server_pid"
