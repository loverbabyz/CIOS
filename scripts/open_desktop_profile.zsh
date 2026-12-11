#!/bin/zsh
set -eu
profile=$1
app="${0:A:h:h}/dist/CIOS-darwin-arm64/CIOS.app"
[[ -d "$app" ]] || app=/Applications/CIOS.app

# Launch Services identifies both desktops as CIOS. Use Electron's per-profile
# singleton to bring an existing window forward, including a signed-in member.
lock=$(/usr/bin/readlink "$profile/entry/SingletonLock") || lock=''
pid=${lock##*-}
if [[ "$pid" == <-> ]]; then
  if /usr/bin/osascript -l JavaScript - "$pid" <<'JXA'
ObjC.import('AppKit')
function run(argv) {
  const app = $.NSRunningApplication.runningApplicationWithProcessIdentifier(Number(argv[0]))
  if (!app || ObjC.unwrap(app.bundleIdentifier) !== 'org.cios.workbench') throw Error('CIOS is not running')
  app.unhide
  if (!app.activateWithOptions($.NSApplicationActivateIgnoringOtherApps)) throw Error('Cannot activate CIOS')
}
JXA
  then exit 0; fi
fi
exec /usr/bin/open -n -a "$app" --args "--cios-profile=$profile"
