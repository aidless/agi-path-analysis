#!/usr/bin/env bash
# Day 1 验收命令
set -euo pipefail
cd "$(dirname "$0")"
python3 tools/score_paths.py --selftest
echo "check OK"
