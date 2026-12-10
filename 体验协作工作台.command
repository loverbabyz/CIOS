#!/bin/zsh
cd -- "${0:A:h}" || exit 1
if [[ ! -x .venv/bin/python ]]; then
    print -u2 "请先按同目录《开始使用.md》安装离线依赖。"
    exit 1
fi
exec .venv/bin/python examples/mission_demo.py "$@"
