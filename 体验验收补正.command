#!/bin/zsh
cd -- "${0:A:h}" || exit 1
exec "./体验模型协作.command" --prepare-correction "$@"
