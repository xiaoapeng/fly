#!/bin/sh
set -u

fail() {
    status=$1
    shift
    printf '%s\n' "$*" >&2
    exit "$status"
}

partition=
scan=
while [ "$#" -gt 0 ]; do
    case "$1" in
        --partition)
            [ "$#" -ge 2 ] && [ -z "$partition" ] || fail 2 "Use --partition <name> once."
            case "$2" in
                ''|-*) fail 2 "Use --partition <name>." ;;
            esac
            partition=$2
            shift
            ;;
        --scan) scan=1 ;;
        --help|-h)
            printf '%s\n' 'Usage: ./log.sh [--partition <name> | --scan]'
            exit 0
            ;;
        *) fail 2 "Unknown option: $1. Run ./log.sh --help." ;;
    esac
    shift
done
[ -z "$scan" ] || [ -z "$partition" ] || fail 2 "Choose either --partition or --scan."

CDPATH='' cd -P "$(dirname "$0")" || exit 1
case "$(uname -s):$(uname -m)" in
    Darwin:*) reader=tool/jlink/macos/rtt-shell ;;
    Linux:x86_64|Linux:amd64) reader=tool/jlink/linux-x64/rtt-shell ;;
    Linux:i?86|Linux:x86) reader=tool/jlink/linux-x86/rtt-shell ;;
    *) fail 1 "The package does not include an RTT reader for this platform." ;;
esac
[ -f "$reader" ] && [ -x "$reader" ] || fail 1     "RTT reader missing or not executable: $reader. Extract the complete ZIP and preserve permissions."

tab=$(printf '\t')
device=
interface=
speed=
settings=jlink-settings.tsv
[ -r "$settings" ] || fail 1 "Cannot read $settings. Extract the complete ZIP."
while IFS="$tab" read -r key value; do
    case "$key" in
        device) device=$value ;;
        interface) interface=$value ;;
        speed) speed=$value ;;
    esac
done < "$settings"
[ -n "$device" ] && [ -n "$interface" ] && [ -n "$speed" ] || fail 1     "Missing J-Link device, interface or speed in $settings. Extract the complete ZIP."

address=
if [ -z "$scan" ]; then
    addresses=rtt-addresses.tsv
    [ -r "$addresses" ] || fail 1 "Cannot read $addresses. Extract the complete ZIP."
    multiple=
    candidates=
    while IFS="$tab" read -r name version candidate extra; do
        if [ -z "$name$version$candidate$extra" ]; then
            continue
        fi
        [ -n "$name" ] && [ -n "$version" ] && [ -z "$extra" ] || fail 1 "Invalid row in $addresses."
        case "$candidate" in
            0x?*) ;;
            *) fail 1 "Invalid RTT address in $addresses." ;;
        esac
        case "${candidate#0x}" in
            *[!0-9a-fA-F]*) fail 1 "Invalid RTT address in $addresses." ;;
        esac
        if [ -n "$partition" ] && [ "$partition" != "$name" ]; then
            continue
        fi
        if [ -z "$address" ]; then
            address=$candidate
        elif [ "$address" != "$candidate" ]; then
            multiple=1
        fi
        candidates="$candidates
  $name $version at $candidate"
    done < "$addresses"
    if [ -n "$multiple" ]; then
        printf 'Multiple RTT addresses are available:%s\n' "$candidates" >&2
        if [ -n "$partition" ]; then
            fail 2 "The selected partition has multiple RTT addresses. Use --scan."
        fi
        fail 2 "Run ./log.sh --partition <name> or ./log.sh --scan."
    fi
    if [ -z "$address" ] && [ -n "$partition" ]; then
        fail 2 "No RTT address for partition $partition. Run ./log.sh --scan."
    fi
fi

if [ -n "$address" ]; then
    printf 'RTT address from packaged symbols:%s\n' "$candidates"
    set -- --addr "$address"
elif [ -n "$scan" ]; then
    printf '%s\n' 'RTT scan requested.'
else
    printf '%s\n' 'No RTT address in packaged symbols. Scanning for the RTT control block.'
fi
interface=$(printf '%s' "$interface" | tr '[:upper:]' '[:lower:]')
log_path=$PWD/log.txt
timestamp=$(date -u '+%Y-%m-%dT%H:%M:%SZ') || fail 1 "Cannot determine the RTT session start time."
printf '\n--- RTT session started %s ---\n' "$timestamp" >> "$log_path" || fail 1     "Cannot append the RTT session to $log_path. Check write permissions."

# The reader displays received bytes in the terminal and also appends them to
# its output file. Leaving its terminal descriptors intact preserves RTT input.
tty_state=
if [ -t 0 ]; then
    tty_state=$(stty -g 2>/dev/null) || tty_state=
fi
finish() {
    status=$1
    if [ -n "$tty_state" ]; then
        stty "$tty_state" 2>/dev/null || :
    fi
    if [ "$status" -eq 0 ]; then
        printf '\nRTT log saved to %s\n' "$log_path"
    else
        printf '\nRTT session ended with status %s. Log saved to %s\n' "$status" "$log_path" >&2
    fi
    exit "$status"
}

reader_pid=
cancel() {
    trap '' HUP INT TERM
    if [ -n "$reader_pid" ]; then
        kill -TERM "$reader_pid" 2>/dev/null || :
        wait "$reader_pid" 2>/dev/null || :
    fi
    finish "$1"
}
trap 'cancel 129' HUP
trap 'cancel 130' INT
trap 'cancel 143' TERM
exec 3<&0
"$reader" --device "$device" --if "$interface" --speed "$speed" "$@" --out_log log.txt <&3 3<&- &
reader_pid=$!
wait "$reader_pid"
reader_status=$?
reader_pid=
finish "$reader_status"
