#!/bin/sh

case "${1-}" in
    --help|-h) printf 'Usage: %s [--nowait]\n' "$0"; exit 0 ;;
    --nowait) shift ;;
esac
if [ "$#" -ne 0 ]; then
    printf 'Usage: %s [--nowait]\n' "$0" >&2
    exit 2
fi

if ! CDPATH= cd -P "$(dirname "$0")"; then
    printf 'Could not open the extracted J-Link package.\n' >&2
    exit 1
fi
if [ ! -r jlink-settings.tsv ] || [ ! -r download.jlink ]; then
    printf 'J-Link setup failed: extract the complete offline ZIP before burning.\n' >&2
    exit 1
fi

tab=$(printf '\t')
device= interface= speed= scan_chain=
while IFS="$tab" read -r key value; do
    case "$key" in
        device) device=$value ;;
        interface) interface=$value ;;
        speed) speed=$value ;;
        scan_chain) scan_chain=$value ;;
    esac
done < jlink-settings.tsv
if [ -z "$device" ] || [ -z "$interface" ] || [ -z "$speed" ] || [ -z "$scan_chain" ]; then
    printf 'J-Link setup failed: jlink-settings.tsv does not contain all probe settings.\n' >&2
    exit 1
fi

commander=${JLINK_EXE:-JLinkExe}
if ! command -v "$commander" >/dev/null 2>&1; then
    if [ -z "${JLINK_EXE:-}" ] && [ "$(uname -s)" = Darwin ] &&
        [ -x /Applications/SEGGER/JLink/JLinkExe ]; then
        commander=/Applications/SEGGER/JLink/JLinkExe
    else
        printf 'J-Link setup failed: install SEGGER J-Link Commander (JLinkExe) or set JLINK_EXE.\n' >&2
        exit 127
    fi
fi

printf 'Programming %s using %s at %s kHz.\n' "$device" "$interface" "$speed"
"$commander" -ExitOnError 1 -NoGui 1 -AutoConnect 1 -Device "$device" -If "$interface" \
    -Speed "$speed" -JTAGConf "$scan_chain" -CommandFile download.jlink
status=$?
if [ "$status" -eq 0 ]; then
    printf 'J-Link programming and verification completed.\n'
else
    printf 'J-Link programming or verification failed (exit %s). Check the message above, probe and target power.\n' "$status" >&2
fi
exit "$status"
