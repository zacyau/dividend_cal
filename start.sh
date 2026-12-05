#!/usr/bin/env bash
# 一键启动：创建虚拟环境（首次）→ 安装依赖 → 启动服务，默认 http://127.0.0.1:8000
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then python3 -m venv .venv; fi
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install -q -r requirements.txt
python run.py
