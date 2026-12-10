#!/bin/zsh
cd -- "${0:A:h}" || exit 1
app=dist/CIOS-darwin-arm64/CIOS.app
[[ -d "$app" ]] || app=/Applications/CIOS.app
exec open "$app"
