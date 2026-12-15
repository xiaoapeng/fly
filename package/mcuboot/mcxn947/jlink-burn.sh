# Only a freshly captured state can authorize a direct MCUboot installation.
read_hex() {
    [ -f "$work/$1" ] && [ "$(wc -c < "$work/$1")" -eq "$2" ] || return 1
    od -An -v -tx1 "$work/$1" | tr -d '[:space:]'
}
check_target() {
    size=${1%% *} expected=${1#* }
    printf '%s\n' "$1" | grep -Eq '^[0-9]+ (-|native|legacy|offset-v1|[0-9a-f]{64})$' ||
        fail 'Invalid MCUboot guard.'
    [ "$expected" != legacy ] || fail 'Legacy signed APP lacks a BOOT binding. Use its original SDK and matching BOOT, or rebuild a bound APP.'
    case "$size" in ''|*[!0-9]*) fail 'Invalid MCUboot BOOT size.' ;; esac
    [ "$size" -le @boot_capacity@ ] || fail 'Invalid MCUboot BOOT size.'
    {
        printf 'SaveBin "%s/mailbox", @mailbox@, 0x24\n' "$work"
        printf 'SaveBin "%s/primary", @primary@, @sector_hex@\n' "$work"
        printf 'SaveBin "%s/secondary", @secondary@, 0x10\n' "$work"
        printf 'SaveBin "%s/vectors", @vectors@, 0x8\n' "$work"
        printf 'SaveBin "%s/header", @header@, 0x4\n' "$work"
        printf 'SaveBin "%s/phase", @phase@, 0x4\n' "$work"
        if [ "$size" -gt 0 ]; then printf 'SaveBin "%s/boot", @vectors@, 0x%x\n' "$work" "$size"; fi
        printf 'qc\n'
    } > "$work/check.jlink" || fail 'Cannot prepare MCUboot preflight.'
    "$commander" -ExitOnError 1 -NoGui 1 -AutoConnect 1 -Device "$device" -If "$interface" \
        -Speed "$speed" -JTAGConf "$scan_chain" -CommandFile "$work/check.jlink" > "$work/preflight.log"
    code=$?
    cat "$work/preflight.log"
    [ "$code" = 0 ] || fail 'Could not check MCUboot state.'
    serial=$(awk '/^S\/N:[[:space:]]*[1-9][0-9]*[[:space:]]*$/ { print $2 }' "$work/preflight.log")
    case "$serial" in ''|*[!0-9]*) fail 'Cannot identify one J-Link probe. No firmware programmed.' ;; esac
    mailbox=$(read_hex mailbox 36) && sector=$(read_hex primary @sector_size@) && secondary=$(read_hex secondary 16) &&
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
        fail 'MCUboot secondary slot has existing data at @secondary@. Check the migration layout and back up the data.'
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
                printf 'Initializing MCUboot primary state sector [@primary@, @sector_end@).\n'
                dd if=/dev/zero bs=@sector_size@ count=1 2>/dev/null | LC_ALL=C tr '\000' '\377' > "$work/.primary-reset.bin"
                [ "$(wc -c < "$work/.primary-reset.bin")" -eq @sector_size@ ] || fail 'Cannot prepare MCUboot state sector.'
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

write_target_checks() {
    if [ "$size" -gt 0 ]; then printf 'VerifyBin "%s/boot", @vectors@\n' "$work" || exit 1; fi
    printf 'VerifyBin "%s/phase", @phase@\n' "$work" || exit 1
    printf 'VerifyBin "%s/header", @header@\n' "$work" || exit 1
    printf 'VerifyBin "%s/vectors", @vectors@\n' "$work" || exit 1
    printf 'VerifyBin "%s/secondary", @secondary@\n' "$work" || exit 1
    printf 'VerifyBin "%s/primary", @primary@\n' "$work" || exit 1
    printf 'VerifyBin "%s/mailbox", @mailbox@\n' "$work" || exit 1
    if [ -f "$work/.primary-reset.bin" ]; then
        printf 'exec SetDisableSkipBlankDataOnProg = 1\nr\nh\n' || exit 1
        printf 'loadfile "%s/.primary-reset.bin" @primary@\nVerifyBin "%s/.primary-reset.bin", @primary@\n' "$work" "$work" || exit 1
        printf 'exec SetDisableSkipBlankDataOnProg = 0\n' || exit 1
    fi
}
