function Read-McxState($Name, $Length) {
    $data = [IO.File]::ReadAllBytes((Join-Path $burnWork $Name))
    if ($data.Length -ne $Length) { throw "Incomplete MCUboot $Name read. Nothing programmed." }
    return [BitConverter]::ToString($data).Replace('-', '')
}

function Confirm-McxState([int]$Size, $Expected) {
    if ($Expected -eq 'legacy') {
        throw 'Legacy signed APP lacks a BOOT binding. Use its original SDK and matching BOOT, or rebuild a bound APP.'
    }
    if ($Size -gt @boot_capacity@) { throw 'Invalid MCUboot BOOT size.' }
    [string[]]$reads = @(
        "SaveBin `"$(Join-Path $burnWork mailbox)`", @mailbox@, 0x24"
        "SaveBin `"$(Join-Path $burnWork primary)`", @primary@, @sector_hex@"
        "SaveBin `"$(Join-Path $burnWork secondary)`", @secondary@, 0x10"
        "SaveBin `"$(Join-Path $burnWork vectors)`", @vectors@, 0x8"
        "SaveBin `"$(Join-Path $burnWork header)`", @header@, 0x4"
        "SaveBin `"$(Join-Path $burnWork phase)`", @phase@, 0x4"
    )
    if ($Size -gt 0) {
        $reads += "SaveBin `"$(Join-Path $burnWork boot)`", @vectors@, 0x$($Size.ToString('x'))"
    }
    $reads += 'qc'
    [IO.File]::WriteAllLines($scriptPath, $reads, [Text.UTF8Encoding]::new($false))
    $report = @(& $commander @nativeArgs)
    $report | ForEach-Object { [Console]::WriteLine($_) }
    if ($LASTEXITCODE -ne 0) { throw 'Could not check MCUboot state.' }
    $serials = @(foreach ($line in $report) {
        if ($line -match '^S/N:\s*([1-9][0-9]*)\s*$') { $Matches[1] }
    })
    if ($serials.Count -ne 1) { throw 'Cannot identify one J-Link probe. No firmware programmed.' }
    $mailbox = Read-McxState mailbox 36
    $sector = Read-McxState primary @sector_size@
    $primary = $sector.Substring($sector.Length - 96)
    $secondary = Read-McxState secondary 16
    $vectors = Read-McxState vectors 8
    $signed = (Read-McxState header 4) -eq '3DB8F396'
    $phase = Read-McxState phase 4
    $running = $mailbox.StartsWith('464C5931')
    $magic = '10002DE15D29410B8D77679C110F1F8A'
    $blank = $primary -eq ('F' * 96)
    $confirmed = $primary -match "^01.{30}01.{30}$magic$"
    $mailboxIdle = $phase -eq '03000000' -and $running -and
        $mailbox.EndsWith('00000000') -and $mailbox.Substring(8, 8) -eq $mailbox.Substring(16, 8)
    $native = $vectors -match '^00[CE]00420.[13579BDF]..0[0-9AB]00$' -and $vectors -notmatch '^.{10}0[0-3]0000$'
    if ($signed -and $running -and -not $mailboxIdle) { $native = $false }
    # A known native reset vector permits application data in both slots.
    if ($native -and $Size -eq 0 -and $Expected -eq 'native') { return $serials[0] }
    if ($native -and $Expected -eq 'offset-v1' -and $secondary -ne ('F' * 32)) {
        throw 'MCUboot secondary slot has existing data at @secondary@. Check the migration layout and back up the data.'
    }
    $plain = $native -and (-not $primary.EndsWith($magic) -or $confirmed)
    $factory = $vectors -eq ('F' * 16) -and -not $signed -and -not $running -and $blank
    $idle = $vectors.StartsWith('E0FF0520') -and $signed -and $mailboxIdle -and ($blank -or $confirmed)
    if ($secondary -ne ('F' * 32) -or -not ($plain -or $factory -or $idle)) {
        throw 'MCUboot update active or state unknown. Check mcuboot.py status, confirm the trial or reset to revert.'
    }
    if ($plain -and $Expected -eq 'offset-v1' -and $sector -ne ('F' * @sector_chars@)) {
        [Console]::WriteLine('Initializing MCUboot primary state sector [@primary@, @sector_end@).')
        [IO.File]::WriteAllBytes((Join-Path $burnWork '.primary-reset.bin'), [byte[]](@(255) * @sector_size@))
    }
    if ($Size -gt 0) {
        $boot = Join-Path $burnWork boot
        if (-not $idle -or ([IO.FileInfo]::new($boot)).Length -ne $Size -or
            (Get-BytesDigest ([IO.File]::ReadAllBytes($boot))) -ne $Expected) {
            throw 'APP-only requires a running confirmed APP and matching BOOT. Use the full package first.'
        }
    }
    return $serials[0]
}

function Confirm-Target($Guard) {
    if ($Guard -notmatch '^([0-9]+) (-|native|legacy|offset-v1|[0-9a-f]{64})$') { throw 'Invalid MCUboot guard.' }
    $bootSize, $bootHash = $Matches[1], $Matches[2]
    $serial = Confirm-McxState $bootSize $bootHash
    # ExitOnError checks the captured state before reset or halt.
    $checks = @(
        if ([int]$bootSize -gt 0) { "VerifyBin `"$(Join-Path $burnWork boot)`", @vectors@" }
        "VerifyBin `"$(Join-Path $burnWork phase)`", @phase@"
        "VerifyBin `"$(Join-Path $burnWork header)`", @header@"
        "VerifyBin `"$(Join-Path $burnWork vectors)`", @vectors@"
        "VerifyBin `"$(Join-Path $burnWork secondary)`", @secondary@"
        "VerifyBin `"$(Join-Path $burnWork primary)`", @primary@"
        "VerifyBin `"$(Join-Path $burnWork mailbox)`", @mailbox@"
    )
    $sectorFile = Join-Path $burnWork '.primary-reset.bin'
    if ([IO.File]::Exists($sectorFile)) {
        $checks += @('exec SetDisableSkipBlankDataOnProg = 1', 'r', 'h',
                     "loadfile `"$sectorFile`" @primary@", "VerifyBin `"$sectorFile`", @primary@",
                     'exec SetDisableSkipBlankDataOnProg = 0')
    }
    return @{ Serial = $serial; Checks = $checks }
}
