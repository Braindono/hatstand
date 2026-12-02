# hatstand_lib.sh: shell helpers sourced by install_hatstand.sh (and tested with a fake launchctl).
# LAUNCHCTL overrides the launchctl binary (tests); HATSTAND_WAIT_STEPS x HATSTAND_WAIT_SLEEP is the unload wait (default 20 x 0.5 s).
LAUNCHCTL=${LAUNCHCTL:-launchctl}
# wait_unloaded <label>: bootout finishes asynchronously (KeepAlive jobs especially), so poll `print` until the job is gone.
wait_unloaded() {
  local i=0
  while [ $i -lt "${HATSTAND_WAIT_STEPS:-20}" ]; do
    "$LAUNCHCTL" print "gui/$UID_/$1" >/dev/null 2>&1 || return 0
    sleep "${HATSTAND_WAIT_SLEEP:-0.5}"; i=$((i+1))
  done
  return 1
}
