#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  echo "还没有创建 Python 虚拟环境（.venv）。请先运行："
  echo "  uv venv --python 3.12 .venv"
  echo "  uv pip install --python .venv/bin/python -r requirements.txt"
  echo "  .venv/bin/python -m spacy download en_core_web_sm"
  exit 1
fi

exec .venv/bin/python app/main.py "$@"
