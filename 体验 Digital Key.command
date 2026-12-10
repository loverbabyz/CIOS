#!/bin/zsh
cd -- "${0:A:h}" || exit 1
.venv/bin/python examples/enterprise_instance.py demo
result=$?
if [[ -t 0 ]]; then
    read -r "?按回车关闭。"
fi
exit "$result"
