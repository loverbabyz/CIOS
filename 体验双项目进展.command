#!/bin/zsh
set -eu
cd -- "${0:A:h}"
app="$PWD/dist/CIOS-darwin-arm64/CIOS.app"
[[ -d "$app" ]] || app=/Applications/CIOS.app
mkdir -p -m 700 .local
exec open -n -a "$app" --args "--cios-profile=$PWD/.local/project-review-desktop"
