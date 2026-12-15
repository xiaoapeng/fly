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
device= interface= speed= scan_chain= download_sha256=
while IFS="$tab" read -r key value; do
    case "$key" in
        device) device=$value ;;
        interface) interface=$value ;;
        speed) speed=$value ;;
        scan_chain) scan_chain=$value ;;
        download_sha256) download_sha256=$value ;;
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

fail() {
    printf 'J-Link burn failed: %s\n' "$1" >&2
    exit 1
}

# Check a private copy before inserting a per-run receipt after the final Go.
base=${TMPDIR:-/tmp}
work=$(mktemp -d "${base%/}/fly-jlink.XXXXXXXX") || fail 'Check writable temporary storage.'
trap 'rm -f "$work"/* "$work"/.[!.]*; rmdir "$work"' EXIT
trap 'printf "J-Link programming interrupted. Check the target before retrying.\n" >&2; exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
case "$work" in
    *'"'*|*[[:cntrl:]]*) fail 'Use a temporary directory without quotes or control characters.' ;;
esac
cp download.jlink "$work/source" || fail 'Cannot copy download.jlink. Check temporary storage.'
file_sha() {
    if command -v sha256sum >/dev/null 2>&1; then
        result=$(sha256sum < "$1") || return 1
    else
        result=$(shasum -a 256 < "$1") || return 1
    fi
    printf '%s' "${result%% *}"
}
digest=$(file_sha "$work/source") || fail 'Cannot verify download.jlink.'
[ -n "$download_sha256" ] && [ "${digest%% *}" = "$download_sha256" ] ||
    fail 'Missing or changed download.jlink checksum. Extract a complete, newly exported ZIP.'
[ "$(sed -n '1p' "$work/source")" = qc ] || fail 'Invalid download.jlink.'
first=2
boot_size=
while IFS=' ' read -r prefix tag expected size file; do
    case "$prefix $tag" in
        '// BOOT')
            [ "$expected" != unavailable ] || fail 'Cannot verify APP-only BOOT binding. Use a matching full package.'
            boot_address=$expected boot_size=$size boot_digest=$file ;;
        '// SHA256')
            case "$file" in ''|*[!A-Za-z0-9_.-]*) fail 'Invalid package filename.' ;; esac
            cp "./$file" "$work/$file" || fail "Cannot stage $file."
            [ "$(wc -c < "$work/$file")" -eq "$size" ] &&
                actual=$(file_sha "$work/$file") && [ "$actual" = "$expected" ] ||
                fail "Missing or changed $file. Extract a fresh copy of this package." ;;
        *) continue ;;
    esac
    first=$((first + 1))
done < "$work/source"
if [ -n "$boot_size" ]; then
    printf 'SaveBin "%s/installed-boot", %s, 0x%x\nqc\n' "$work" "$boot_address" "$boot_size" > "$work/check.jlink" ||
        fail 'Cannot prepare BOOT read.'
    "$commander" -ExitOnError 1 -NoGui 1 -AutoConnect 1 -Device "$device" -If "$interface" \
        -Speed "$speed" -JTAGConf "$scan_chain" -CommandFile "$work/check.jlink" > "$work/read-boot.log"
    code=$?
    cat "$work/read-boot.log"
    [ "$code" = 0 ] || fail 'Could not read BOOT.'
    serial=$(awk '/^S\/N:[[:space:]]*[1-9][0-9]*[[:space:]]*$/ { sub(/^S\/N:[[:space:]]*/, ""); print $1 }' "$work/read-boot.log")
    case "$serial" in ''|*[!0-9]*) fail 'Cannot identify one J-Link probe. No firmware programmed.' ;; esac
    [ -f "$work/installed-boot" ] && [ "$(wc -c < "$work/installed-boot")" -eq "$boot_size" ] &&
        actual=$(file_sha "$work/installed-boot") && [ "$actual" = "$boot_digest" ] ||
        fail 'APP-only requires a matching BOOT. Use the full package first.'
    set -- -SelectEmuBySN "$serial"
fi
script="$work/download.jlink"
receipt="$work/completed.log"
{
    # Expand only the generated relative BIN paths, preserving spaces.
    FLY_STAGE="$work" awk -v first="$first" '
        NR < first || $0 == "qc" { next }
        /^loadfile "/ { print "loadfile \"" ENVIRON["FLY_STAGE"] "/" substr($0, 11); next }
        { print }
    ' "$work/source" || exit 1
    printf 'Log "%s"\nqc\n' "$receipt"
} > "$script" || fail 'Cannot prepare commands. Check temporary storage.'

printf 'Programming %s using %s at %s kHz.\n' "$device" "$interface" "$speed"
"$commander" -ExitOnError 1 -NoGui 1 -AutoConnect 1 -Device "$device" -If "$interface" \
    -Speed "$speed" -JTAGConf "$scan_chain" "$@" -CommandFile "$script"
status=$?
if [ "$status" -eq 0 ] && { [ ! -f "$receipt" ] || [ ! -s "$receipt" ]; }; then
    fail 'Programming and verification not confirmed. Check for interruption, probe connection, target power and writable temporary storage before retrying.'
elif [ "$status" -eq 0 ]; then
    printf 'J-Link programming and verification completed.\n'
else
    printf 'J-Link programming or verification failed (exit %s). Check the message above, probe and target power.\n' "$status" >&2
fi
exit "$status"
