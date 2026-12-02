#!/bin/bash
# install_hatstand.sh: replace the com.harness.* LaunchAgents with ONE agent that Login Items shows as "HATSTAND".
# Usage: install_hatstand.sh            dry run (prints every step, changes nothing)
#        install_hatstand.sh --apply    do it
#        install_hatstand.sh --undo     put the 13 old plists back and remove HATSTAND (dry run unless --apply is also given)
# Safe to run twice. Archives, never deletes: old plists go to Exchange/_archive/2026-11-20-launchagents/. No network, no model.
set -u
TOOLS=/path/to/hatstand/tools/hatstand
ARCH=${HATSTAND_ARCH:-/path/to/Exchange/_archive/2026-11-20-launchagents}   # env overrides exist for tests
LA=${HATSTAND_LA:-$HOME/Library/LaunchAgents}
APPDIR=${HATSTAND_APPDIR:-$HOME/Library/Application Support/HATSTAND}
BIN="$APPDIR/HATSTAND"
NEW="$LA/com.harness.hatstand.plist"
UID_=$(id -u)
SCHED=${HATSTAND_SCHEDULE:-$TOOLS/schedule.json}
. "$TOOLS/hatstand_lib.sh"
APPLY=0; UNDO=0
for a in "$@"; do case $a in --apply) APPLY=1;; --undo) UNDO=1;; esac; done
run() { echo "+ $*"; if [ $APPLY = 1 ]; then "$@" || { echo "FAILED: $*"; echo "to restore the old jobs run: $0 --undo --apply"; exit 1; }; fi; }
bootout() { echo "+ launchctl bootout gui/$UID_/$1"; if [ $APPLY = 1 ]; then "$LAUNCHCTL" bootout "gui/$UID_/$1" 2>/dev/null || true
  if ! wait_unloaded "$1"; then echo "FAILED: $1 is still loaded after 10 s; to restore run: $0 --undo --apply"; exit 1; fi; fi; }

if [ $UNDO = 1 ]; then
  bootout com.harness.hatstand
  run rm -f "$NEW"
  for f in "$ARCH"/com.harness.*.plist; do
    [ -e "$f" ] || { echo "no archived plists in $ARCH"; exit 1; }
    run cp "$f" "$LA/"
    echo "+ launchctl bootstrap gui/$UID_ $LA/$(basename "$f")"
    if [ $APPLY = 1 ]; then "$LAUNCHCTL" bootstrap "gui/$UID_" "$LA/$(basename "$f")" 2>/dev/null || echo "  (already loaded: ok)"; fi
  done
  echo "undo $([ $APPLY = 1 ] && echo done || echo 'dry run only')"; exit 0
fi

# 1. build the launcher (a binary named HATSTAND) and sign it ad hoc
run mkdir -p "$APPDIR"
if [ -z "${HATSTAND_SKIP_BUILD:-}" ]; then
  run swiftc -O -o "$BIN" "$TOOLS/HATSTAND.swift"
  run codesign --force --sign - --identifier com.example.hatstand "$BIN"
fi
# HATSTAND_EXTRA=<file> replaces schedule_extra.json (tests; a missing file means no extra jobs)
# 2. regenerate the schedule from the live plists unless HATSTAND is already installed (then keep the checked-in table)
# (never from a half-finished state: if the archive already holds plists, the originals there are the source; the count must stay 13)
# Resume-safe: stage the archived originals plus any live plists not archived yet (a partial earlier run), then build from that.
if [ $APPLY = 1 ]; then
  rm -rf "$APPDIR"/stage.* 2>/dev/null        # leftovers of a killed run
  STAGE=$(mktemp -d "$APPDIR/stage.XXXXXX") || { echo "FAILED: cannot make a staging folder"; exit 1; }
  trap 'rm -rf "$STAGE"' EXIT
  for f in "$ARCH"/com.harness.*.plist; do [ -e "$f" ] && cp "$f" "$STAGE/"; done     # archived originals first ...
  NLIVE=0; NARCH=0
  for f in "$LA"/com.harness.*.plist; do                                              # ... a live plist is newer and wins
    [ -e "$f" ] || continue; b=$(basename "$f"); [ "$b" = com.harness.hatstand.plist ] && continue
    NLIVE=$((NLIVE+1))
    if [ -e "$STAGE/$b" ] && ! cmp -s "$f" "$STAGE/$b"; then echo "WARNING: $b differs between LaunchAgents and the archive; using the live one"; fi
    cp "$f" "$STAGE/"
  done
  NARCH=$(ls "$ARCH"/com.harness.*.plist 2>/dev/null | wc -l | tr -d ' ')
  echo "resume check: $NLIVE plists live, $NARCH already archived"
  run python3 "$TOOLS/hatstand_gen_schedule.py" "$STAGE" "$SCHED.new"
  N=$(python3 -c "import json;print(len(json.load(open('$SCHED.new'))['jobs']))")
  NEXTRA=$(python3 -c "import json;print(len(json.load(open('${HATSTAND_EXTRA:-$TOOLS/schedule_extra.json}'))['jobs']))" 2>/dev/null || echo 0)
  WANT=$((13+NEXTRA))      # 13 old plists plus the extra jobs that have none (hub-backup)
  if [ "$N" != "$WANT" ] && [ -z "${HATSTAND_ALLOW_COUNT:-}" ]; then echo "FAILED: $N jobs found, expected $WANT (set HATSTAND_ALLOW_COUNT=1 if that is intended)"; rm -f "$SCHED.new"; exit 1; fi
  mv "$SCHED.new" "$SCHED"
else
  echo "+ stage the archived originals plus any live plists (live wins), build schedule.json, require exactly 13 old jobs plus the ones in schedule_extra.json (now 23)"
  echo "  now: $(ls "$LA"/com.harness.*.plist 2>/dev/null | grep -vc com.harness.hatstand.plist) plists live, $(ls "$ARCH"/com.harness.*.plist 2>/dev/null | wc -l | tr -d ' ') already archived (more than 0 archived means a resume)"
fi
# 3. archive the old plists, then bootout each
run mkdir -p "$ARCH"
for f in "$LA"/com.harness.*.plist; do
  [ "$(basename "$f")" = com.harness.hatstand.plist ] && continue
  [ -e "$f" ] || continue
  if [ -e "$ARCH/$(basename "$f")" ]; then
    # a live plist that differs from the archived original is kept too, under its own name (never overwritten, never lost)
    cmp -s "$f" "$ARCH/$(basename "$f")" || run cp "$f" "$ARCH/$(basename "$f").live-$(date +%Y%m%d-%H%M%S)"
  else run cp "$f" "$ARCH/"; fi                                    # (macOS cp -n exits 1 when the target exists)
  bootout "$(basename "$f" .plist)"
  run rm "$f"
done
# 4. the one agent
if [ $APPLY = 1 ]; then
cat > "$NEW" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>com.harness.hatstand</string>
<key>ProgramArguments</key><array><string>$BIN</string><string>$TOOLS/hatstand_runtime.py</string></array>
<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
<key>ProcessType</key><string>Background</string>
<key>StandardErrorPath</key><string>/path/to/Exchange/_logs/hatstand/runtime.err</string>
</dict></plist>
PL
else echo "+ write $NEW (label com.harness.hatstand, program $BIN)"; fi
run mkdir -p /path/to/Exchange/_logs/hatstand
bootout com.harness.hatstand
run "$LAUNCHCTL" bootstrap "gui/$UID_" "$NEW"
# 5. verify
if [ $APPLY = 1 ]; then sleep 3; "$LAUNCHCTL" print "gui/$UID_/com.harness.hatstand" | grep -E "state|program" ; /usr/bin/python3 "$TOOLS/hatstand_runtime.py" --schedule "$SCHED" --next; fi
echo "$([ $APPLY = 1 ] && echo done || echo 'dry run only; add --apply')"
