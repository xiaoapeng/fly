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
trap 'rm -f "$work"/*.bin "$work/.primary-reset.bin" "$work/source" "$work/download.jlink" "$work/completed.log" "$work/check.jlink" "$work/preflight.log" "$work/mailbox" "$work/primary" "$work/secondary" "$work/vectors" "$work/header" "$work/phase" "$work/boot"; rmdir "$work"' EXIT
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
# Only a freshly captured state can authorize a direct MCUboot installation.
read_hex() {
    [ -f "$work/$1" ] && [ "$(wc -c < "$work/$1")" -eq "$2" ] || return 1
    od -An -v -tx1 "$work/$1" | tr -d '[:space:]'
}
check_mcuboot() {
    size=$1 expected=$2
    [ "$expected" != legacy ] || fail 'Legacy signed APP lacks a BOOT binding. Use its original SDK and matching BOOT, or rebuild a bound APP.'
    case "$size" in ''|*[!0-9]*) fail 'Invalid MCUboot BOOT size.' ;; esac
    [ "$size" -le 65536 ] || fail 'Invalid MCUboot BOOT size.'
    {
        printf 'SaveBin "%s/mailbox", 0x20054000, 0x24\n' "$work"
        printf 'SaveBin "%s/primary", 0x3e000, 0x2000\n' "$work"
        printf 'SaveBin "%s/secondary", 0x131ff0, 0x10\n' "$work"
        printf 'SaveBin "%s/vectors", 0x0, 0x8\n' "$work"
        printf 'SaveBin "%s/header", 0x10000, 0x4\n' "$work"
        printf 'SaveBin "%s/phase", 0x2005fff0, 0x4\n' "$work"
        if [ "$size" -gt 0 ]; then printf 'SaveBin "%s/boot", 0x0, 0x%x\n' "$work" "$size"; fi
        printf 'qc\n'
    } > "$work/check.jlink" || fail 'Cannot prepare MCUboot preflight.'
    "$commander" -ExitOnError 1 -NoGui 1 -AutoConnect 1 -Device "$device" -If "$interface" \
        -Speed "$speed" -JTAGConf "$scan_chain" -CommandFile "$work/check.jlink" > "$work/preflight.log"
    code=$?
    cat "$work/preflight.log"
    [ "$code" = 0 ] || fail 'Could not check MCUboot state.'
    serial=$(awk '/^S\/N:[[:space:]]*[1-9][0-9]*[[:space:]]*$/ { print $2 }' "$work/preflight.log")
    case "$serial" in ''|*[!0-9]*) fail 'Cannot identify one J-Link probe. No firmware programmed.' ;; esac
    mailbox=$(read_hex mailbox 36) && sector=$(read_hex primary 8192) && secondary=$(read_hex secondary 16) &&
        vectors=$(read_hex vectors 8) && header=$(read_hex header 4) && phase=$(read_hex phase 4) ||
        fail 'Could not read MCUboot state. No firmware programmed.'
    busy='MCUboot update active or state unknown. Check mcuboot.py status, confirm the trial or reset to revert.'
    native=no
    case "$vectors" in
        00[ce]00420?[13579bdf]??0[0-9ab]00)
            case "$vectors" in ??????????0[0-3]0000) ;; *) native=yes ;; esac ;;
    esac
    mailbox_idle=no
    case "$mailbox:$phase" in
        464c5931*00000000:03000000)
            if [ "$(printf '%s' "$mailbox" | cut -c9-16)" = "$(printf '%s' "$mailbox" | cut -c17-24)" ]; then
                mailbox_idle=yes
            fi ;;
    esac
    case "$header:$mailbox:$mailbox_idle" in 3db8f396:464c5931*:no) native=no ;; esac
    # A known native reset vector permits application data in both slots.
    if [ "$native" = yes ] && [ "$size" -eq 0 ] && [ "$expected" = native ]; then
        return 0
    fi
    if [ "$native" = yes ] && [ "$expected" = offset-v1 ] && [ "$secondary" != ffffffffffffffffffffffffffffffff ]; then
        fail 'MCUboot secondary slot has existing data at 0x131ff0. Check the migration layout and back up the data.'
    fi
    [ "$secondary" = ffffffffffffffffffffffffffffffff ] || fail "$busy"
    primary=$(printf '%s' "$sector" | tail -c 96)
    magic=10002de15d29410b8d77679c110f1f8a
    idle=no
    case "$native:$vectors:$header:$mailbox" in
        no:e0ff0520*:3db8f396:*)
            [ "$mailbox_idle" = yes ] || fail "$busy"
            printf '%s\n' "$primary" | grep -Eq "^(f{96}|01.{30}01.{30}$magic)$" || fail "$busy"
            idle=yes ;;
        yes:*)
            case "$primary" in *"$magic")
                printf '%s\n' "$primary" | grep -Eq "^01.{30}01.{30}$magic$" || fail "$busy" ;;
            esac
            if [ "$expected" = offset-v1 ] && ! printf '%s\n' "$sector" | grep -Eq '^f+$'; then
                printf 'Initializing MCUboot primary state sector [0x3e000, 0x40000).\n'
                dd if=/dev/zero bs=8192 count=1 2>/dev/null | LC_ALL=C tr '\000' '\377' > "$work/.primary-reset.bin"
                [ "$(wc -c < "$work/.primary-reset.bin")" -eq 8192 ] || fail 'Cannot prepare MCUboot state sector.'
            fi ;;
        no:*:3db8f396:*|no:*:*:464c5931*) fail "$busy" ;;
        no:ffffffffffffffff:*) printf '%s\n' "$primary" | grep -Eq '^f{96}$' || fail "$busy" ;;
        *) fail "$busy" ;;
    esac
    if [ "$size" -gt 0 ]; then
        [ "$idle" = yes ] && [ -f "$work/boot" ] && [ "$(wc -c < "$work/boot")" -eq "$size" ] ||
            fail 'APP-only requires a running confirmed APP and matching BOOT. Use the full package first.'
        actual=$(file_sha "$work/boot") || fail 'Cannot verify BOOT.'
        [ "$actual" = "$expected" ] || fail 'APP-only requires a matching BOOT. Use the full package first.'
    fi
}

first=1
if [ "$(sed -n '1p' "$work/source")" = qc ]; then
    guard=$(sed -n '2s|^// MCUboot ||p' "$work/source")
    first=3
    while IFS=' ' read -r prefix tag expected file; do
        [ "$prefix $tag" = '// SHA256' ] || continue
        case "$file" in ''|*[!A-Za-z0-9_.-]*) fail 'Invalid MCUboot package filename.' ;; esac
        cp "./$file" "$work/$file" || fail "Cannot stage $file."
        actual=$(file_sha "$work/$file") && [ "$actual" = "$expected" ] ||
            fail "Missing or changed $file. Extract a fresh copy of this package."
        first=$((first + 1))
    done < "$work/source"
    check_mcuboot "${guard%% *}" "${guard#* }"
    set -- -SelectEmuBySN "$serial"
fi
script="$work/download.jlink"
receipt="$work/completed.log"
{
    # Check again in the programming session before any reset or halt.
    if [ "$first" -gt 1 ]; then
        if [ "$size" -gt 0 ]; then printf 'VerifyBin "%s/boot", 0x0\n' "$work" || exit 1; fi
        printf 'VerifyBin "%s/phase", 0x2005fff0\n' "$work" || exit 1
        printf 'VerifyBin "%s/header", 0x10000\n' "$work" || exit 1
        printf 'VerifyBin "%s/vectors", 0x0\n' "$work" || exit 1
        printf 'VerifyBin "%s/secondary", 0x131ff0\n' "$work" || exit 1
        printf 'VerifyBin "%s/primary", 0x3e000\n' "$work" || exit 1
        printf 'VerifyBin "%s/mailbox", 0x20054000\n' "$work" || exit 1
        if [ -f "$work/.primary-reset.bin" ]; then
            printf 'exec SetDisableSkipBlankDataOnProg = 1\nr\nh\n' || exit 1
            printf 'loadfile "%s/.primary-reset.bin" 0x3e000\nVerifyBin "%s/.primary-reset.bin", 0x3e000\n' "$work" "$work" || exit 1
            printf 'exec SetDisableSkipBlankDataOnProg = 0\n' || exit 1
        fi
        # Expand only the generated relative BIN paths, preserving spaces.
        FLY_STAGE="$work" awk -v first="$first" '
            NR < first || $0 == "qc" { next }
            /^loadfile "/ { print "loadfile \"" ENVIRON["FLY_STAGE"] "/" substr($0, 11); next }
            { print }
        ' "$work/source" || exit 1
    else
        sed '$d' "$work/source" || exit 1
    fi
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
