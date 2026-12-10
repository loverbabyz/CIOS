#!/bin/zsh
cd -- "${0:A:h}" || exit 1
exec .venv/bin/python examples/enterprise_instance.py serve "$@"
