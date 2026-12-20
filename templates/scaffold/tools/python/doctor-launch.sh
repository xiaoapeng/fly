#!/usr/bin/env sh
# Bound Python discovery and the diagnosis before Python is available.
set -eu
scope=$1
root=$2
shift 2
started=$(command -p date +%s)
launcher_pid=$$
FLY_DOCTOR_DEADLINE=$((started + 24))
export FLY_DOCTOR_DEADLINE
child=
watchdog=
phase=version

descendants() {
    # Invoke the system utilities directly through the default search path.
    # Some shells still consult the caller's PATH for `command -p -v`.
    command -p ps -A -o pid= -o ppid= | command -p awk -v root="$1" '
        function show(parent, pid) {
            for (pid in parents)
                if (parents[pid] == parent) { show(pid); print pid }
        }
        NF == 2 { parents[$1] = $2 }
        END { show(root) }
    '
}

finish() {
    status=$1
    trap '' INT TERM ALRM
    if [ -n "$watchdog" ]; then
        kill "$watchdog" 2>/dev/null || true
    fi
    if [ -n "$child" ]; then
        children=$(descendants "$child")
        if [ "$phase" = version ]; then
            # Keep the version wrapper in place until its children have been
            # stopped, so a signal cannot hand them to an unrelated parent.
            for pid in $children; do kill -KILL "$pid" 2>/dev/null || true; done
        fi
        kill -TERM "$child" 2>/dev/null || true
        (command -p sleep 1; kill -KILL "$child" 2>/dev/null || true) &
        killer=$!
        wait "$child" 2>/dev/null || true
        kill "$killer" 2>/dev/null || true
        for pid in $children; do kill -KILL "$pid" 2>/dev/null || true; done
    fi
    exit "$status"
}
trap 'finish 130' INT TERM
trap 'printf "%s\n" "[UNVERIFIED] FLY doctor exceeded its startup or diagnostic deadline." >&2; finish 1' ALRM

start_watchdog() {
    (
        trap 'kill "$sleeper" 2>/dev/null || true; exit 0' TERM
        command -p sleep "$1" &
        sleeper=$!
        wait "$sleeper" || exit 0
        if [ "$2" = deadline ]; then
            kill -ALRM "$launcher_pid" 2>/dev/null || true
        else
            for pid in $(descendants "$child") "$child"; do kill -KILL "$pid" 2>/dev/null || true; done
        fi
    ) &
    watchdog=$!
}

try_python() {
    [ -n "$1" ] || return 1
    command -v "$1" >/dev/null 2>&1 || return 1
    (
        trap '' INT
        exec "$1" -I -B -c 'import sys; sys.exit(sys.version_info < (3, 8))'
    ) </dev/null >/dev/null 2>&1 &
    child=$!
    start_watchdog 1.5 version
    outcome=0
    wait "$child" 2>/dev/null || outcome=$?
    kill "$watchdog" 2>/dev/null || true
    wait "$watchdog" 2>/dev/null || true
    child=
    watchdog=
    if [ "$outcome" -eq 0 ]; then
        python=$1
        return 0
    fi
    if [ "$outcome" -gt 128 ]; then
        printf '[UNVERIFIED] Python startup probe did not respond: %s\n' "$1" >&2
    fi
    return 1
}

python=
try_python "${FLY_PYTHON:-}" || true
if [ -z "$python" ] && [ "$scope" = sdk ]; then
    try_python "$root/.venv/bin/python" || true
fi
if [ -z "$python" ]; then
    try_python python3 || try_python python || true
fi
if [ -z "$python" ] && [ "$scope" = app ]; then
    stored_hint=
    if [ -f "$root/.fly-root" ]; then
        IFS= read -r stored_hint < "$root/.fly-root" || true
    fi
    for hint in "${FLY_ROOT:-}" "$root/fly" "$stored_hint"; do
        case "$hint" in
            '') continue ;;
            /*) ;;
            *) hint=$root/$hint ;;
        esac
        if try_python "$hint/.venv/bin/python"; then
            break
        fi
    done
fi
if [ -z "$python" ]; then
    printf '%s\n' '[FAIL] Python 3.8 or later is required. Install Python or set FLY_PYTHON to a working interpreter.' >&2
    exit 1
fi

remaining=$((27 - ($(command -p date +%s) - started)))
if [ "$remaining" -le 0 ]; then
    printf '%s\n' '[UNVERIFIED] FLY doctor exceeded its startup deadline.' >&2
    exit 1
fi
phase=diagnostic
if [ "$scope" = sdk ]; then
    "$python" -B "$root/tools/python/doctor.py" "$@" </dev/null &
else
    "$python" -B "$root/tools/python/setup_fly.py" --build doctor "$@" </dev/null &
fi
child=$!
start_watchdog "$remaining" deadline
outcome=0
wait "$child" || outcome=$?
child=
finish "$outcome"
