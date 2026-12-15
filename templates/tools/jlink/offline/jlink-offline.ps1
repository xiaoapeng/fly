$ErrorActionPreference = 'Stop'

function Require-File($RelativePath) {
    $path = Join-Path $PSScriptRoot $RelativePath
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Missing package file $path. Extract the complete J-Link ZIP and try again."
    }
    return $path
}

function Get-JLinkSettings {
    $settings = @{}
    $path = Require-File 'jlink-settings.tsv'
    foreach ($line in [IO.File]::ReadAllLines($path, [Text.Encoding]::UTF8)) {
        $name, $value = $line -split "`t", 2
        if (-not $name -or -not $value -or $value.Contains("`t") -or $settings.ContainsKey($name)) {
            throw 'Invalid jlink-settings.tsv. Extract a new copy of the package.'
        }
        $settings[$name] = $value
    }
    foreach ($name in 'device', 'interface', 'speed', 'scan_chain') {
        if (-not $settings.ContainsKey($name)) {
            throw "Missing $name in jlink-settings.tsv. Extract a new copy of the package."
        }
    }
    return $settings
}

# Use the same .NET implementation even when the host has no utility module.
function Get-BytesDigest([byte[]]$Bytes) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        return [BitConverter]::ToString($sha.ComputeHash($Bytes)).Replace('-', '')
    } finally {
        $sha.Dispose()
    }
}

function Read-McxState($Name, $Length) {
    $data = [IO.File]::ReadAllBytes((Join-Path $burnWork $Name))
    if ($data.Length -ne $Length) { throw "Incomplete MCUboot $Name read. Nothing programmed." }
    return [BitConverter]::ToString($data).Replace('-', '')
}

function Confirm-McxState([int]$Size, $Expected) {
    if ($Expected -eq 'legacy') {
        throw 'Legacy signed APP lacks a BOOT binding. Use its original SDK and matching BOOT, or rebuild a bound APP.'
    }
    if ($Size -gt 65536) { throw 'Invalid MCUboot BOOT size.' }
    [string[]]$reads = @(
        "SaveBin `"$(Join-Path $burnWork mailbox)`", 0x20054000, 0x24"
        "SaveBin `"$(Join-Path $burnWork primary)`", 0x3e000, 0x2000"
        "SaveBin `"$(Join-Path $burnWork secondary)`", 0x131ff0, 0x10"
        "SaveBin `"$(Join-Path $burnWork vectors)`", 0x0, 0x8"
        "SaveBin `"$(Join-Path $burnWork header)`", 0x10000, 0x4"
        "SaveBin `"$(Join-Path $burnWork phase)`", 0x2005fff0, 0x4"
    )
    if ($Size -gt 0) {
        $reads += "SaveBin `"$(Join-Path $burnWork boot)`", 0x0, 0x$($Size.ToString('x'))"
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
    $sector = Read-McxState primary 8192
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
        throw 'MCUboot secondary slot has existing data at 0x131ff0. Check the migration layout and back up the data.'
    }
    $plain = $native -and (-not $primary.EndsWith($magic) -or $confirmed)
    $factory = $vectors -eq ('F' * 16) -and -not $signed -and -not $running -and $blank
    $idle = $vectors.StartsWith('E0FF0520') -and $signed -and $mailboxIdle -and ($blank -or $confirmed)
    if ($secondary -ne ('F' * 32) -or -not ($plain -or $factory -or $idle)) {
        throw 'MCUboot update active or state unknown. Check mcuboot.py status, confirm the trial or reset to revert.'
    }
    if ($plain -and $Expected -eq 'offset-v1' -and $sector -ne ('F' * 16384)) {
        [Console]::WriteLine('Initializing MCUboot primary state sector [0x3e000, 0x40000).')
        [IO.File]::WriteAllBytes((Join-Path $burnWork '.primary-reset.bin'), [byte[]](@(255) * 8192))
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

function Get-RttAddress($Partition, $Scan) {
    if ($Scan) {
        [Console]::WriteLine('RTT address: scanning as requested.')
        return
    }

    $path = Require-File 'rtt-addresses.tsv'
    $candidates = @(
        foreach ($line in [IO.File]::ReadAllLines($path, [Text.Encoding]::UTF8)) {
            $name, $version, $address = $line -split "`t", 3
            if ($name -notmatch '^[a-z0-9][a-z0-9_.-]*$' -or $version -notmatch '^v[0-9]+\.[0-9]+\.[0-9]+(?:\+[0-9]+)?$' -or
                $address -notmatch '^0x(?:0|[1-9a-f][0-9a-f]*)$') {
                throw 'Invalid rtt-addresses.tsv. Extract a new copy of the package.'
            }
            [PSCustomObject]@{ Partition = $name; Version = $version; Address = $address }
        }
    )

    if ($Partition) {
        $selected = @($candidates | Where-Object { $_.Partition -ceq $Partition })
    } else {
        $selected = $candidates
    }
    $addresses = @($selected | Select-Object -ExpandProperty Address -Unique)
    if ($addresses.Count -eq 1) {
        foreach ($item in $selected) {
            [Console]::WriteLine("RTT address for $($item.Partition) $($item.Version): $($item.Address)")
        }
        return $addresses[0]
    }
    if (-not $Partition -and $addresses.Count -eq 0) {
        [Console]::WriteLine('No RTT symbol address in this package. Scanning for the RTT control block.')
        return
    }

    [Console]::Error.WriteLine('RTT address candidates:')
    foreach ($item in $candidates) {
        [Console]::Error.WriteLine("  $($item.Partition) $($item.Version) at $($item.Address)")
    }
    if ($addresses.Count -gt 1 -and -not $Partition) {
        throw [ArgumentException]::new('Multiple RTT addresses. Run log.bat --partition NAME or log.bat --scan.')
    }
    if ($addresses.Count -gt 1) {
        throw [ArgumentException]::new("Partition $Partition has multiple RTT addresses. Run log.bat --scan.")
    }
    throw [ArgumentException]::new("No RTT address for partition $Partition. Select a listed partition or run log.bat --scan.")
}

$mode = $args[0]
$noWait = $args -contains '--nowait'
$scan = $false
$partition = $null
$usage = 'Usage: burn.bat [--nowait] | log.bat [--partition NAME | --scan] [--nowait]'
$stage = 'reading options'
$exitCode = 2
$enteredPackage = $false
$burnWork = $null
try {
    if ($mode -notin 'burn', 'log') {
        throw $usage
    }
    for ($index = 1; $index -lt $args.Count; $index++) {
        switch ($args[$index]) {
            '--nowait' {}
            '--help' { [Console]::WriteLine($usage); exit 0 }
            '--scan' {
                if ($mode -ne 'log') { throw $usage }
                $scan = $true
            }
            '--partition' {
                $index++
                if ($mode -ne 'log' -or $partition -or $index -ge $args.Count -or
                    $args[$index] -notmatch '^[a-z0-9][a-z0-9_.-]*$') { throw $usage }
                $partition = $args[$index]
            }
            default { throw $usage }
        }
    }
    if ($scan -and $partition) { throw $usage }

    $exitCode = 1
    $stage = 'opening the offline package'
    Push-Location -LiteralPath $PSScriptRoot
    $enteredPackage = $true
    $settings = Get-JLinkSettings
    if ([Environment]::Is64BitOperatingSystem) {
        $platformDir = 'tool/jlink/win-x64'
        $dllName = 'JLink_x64.dll'
    } else {
        $platformDir = 'tool/jlink/win-x86'
        $dllName = 'JLinkARM.dll'
    }
    $null = Require-File "$platformDir/$dllName"

    if ($mode -eq 'burn') {
        $commander = Require-File "$platformDir/JLink.exe"
        $source = Require-File 'download.jlink'
        $bytes = [IO.File]::ReadAllBytes($source)
        $digest = Get-BytesDigest $bytes
        if ($digest -ne $settings.download_sha256) {
            throw 'Missing or changed download.jlink checksum. Extract a complete, newly exported ZIP.'
        }

        # Only this run can produce this log, after all LoadFile commands and Go.
        $folder = Join-Path ([IO.Path]::GetTempPath()) ("fly-jlink-" + [Guid]::NewGuid().ToString('N'))
        $burnWork = (New-Item -ItemType Directory -Path $folder).FullName
        $receipt = Join-Path $burnWork 'completed.log'
        $scriptPath = Join-Path $burnWork 'download.jlink'
        $commands = [Text.Encoding]::UTF8.GetString($bytes)
        if (-not $commands.EndsWith("qc`n")) { throw 'Incomplete download.jlink. Extract a fresh ZIP.' }
        $commands = $commands.Substring(0, $commands.Length - 3) + "Log `"$receipt`"`nqc`n"
        $nativeArgs = @('-ExitOnError', '1', '-NoGui', '1', '-AutoConnect', '1',
            '-Device', $settings.device, '-If', $settings.interface, '-Speed', $settings.speed,
            '-JTAGConf', $settings.scan_chain, '-CommandFile', $scriptPath)
        if ($commands.StartsWith("qc`n")) {
            $stage = 'checking MCUboot update state'
            if ($commands -notmatch '^qc\n// MCUboot ([0-9]+) (-|native|legacy|offset-v1|[0-9a-f]{64})\n') { throw 'Invalid MCUboot guard.' }
            $bootSize, $bootHash = $Matches[1], $Matches[2]
            $commands = $commands.Substring($Matches[0].Length)
            while ($commands -match '^// SHA256 ([0-9a-f]{64}) ([A-Za-z0-9_.-]+)\n') {
                $file = Require-File $Matches[2]
                $copy = Join-Path $burnWork $Matches[2]
                [IO.File]::Copy($file, $copy)
                if ((Get-BytesDigest ([IO.File]::ReadAllBytes($copy))) -ne $Matches[1]) {
                    throw "Changed $file. Extract a fresh copy of this package."
                }
                $commands = $commands.Substring($Matches[0].Length)
            }
            $commands = $commands.Replace('loadfile "', 'loadfile "' + $burnWork + [IO.Path]::DirectorySeparatorChar)
            $serial = Confirm-McxState $bootSize $bootHash
            $nativeArgs = @('-SelectEmuBySN', $serial) + $nativeArgs
            # ExitOnError checks the captured state before reset or halt.
            $checks = @(
                if ([int]$bootSize -gt 0) { "VerifyBin `"$(Join-Path $burnWork boot)`", 0x0" }
                "VerifyBin `"$(Join-Path $burnWork phase)`", 0x2005fff0"
                "VerifyBin `"$(Join-Path $burnWork header)`", 0x10000"
                "VerifyBin `"$(Join-Path $burnWork vectors)`", 0x0"
                "VerifyBin `"$(Join-Path $burnWork secondary)`", 0x131ff0"
                "VerifyBin `"$(Join-Path $burnWork primary)`", 0x3e000"
                "VerifyBin `"$(Join-Path $burnWork mailbox)`", 0x20054000"
            )
            $sectorFile = Join-Path $burnWork '.primary-reset.bin'
            if ([IO.File]::Exists($sectorFile)) {
                $checks += @('exec SetDisableSkipBlankDataOnProg = 1', 'r', 'h',
                             "loadfile `"$sectorFile`" 0x3e000", "VerifyBin `"$sectorFile`", 0x3e000",
                             'exec SetDisableSkipBlankDataOnProg = 0')
            }
            $commands = ($checks -join "`n") + "`n" + $commands
        }
        [IO.File]::WriteAllText($scriptPath, $commands, [Text.UTF8Encoding]::new($false))
        $stage = 'programming and verifying firmware'
        [Console]::WriteLine("Programming and verifying $($settings.device) via $($settings.interface)...")
        & $commander @nativeArgs
        $exitCode = $LASTEXITCODE
        if ($exitCode -ne 0) { throw "J-Link Commander exited with code $exitCode." }
        if (-not [IO.File]::Exists($receipt) -or ([IO.FileInfo]::new($receipt)).Length -eq 0) {
            throw 'Programming and verification not confirmed. Check for interruption and writable temporary storage before retrying.'
        }
        [Console]::WriteLine('Firmware programmed and verified. J-Link reset and started the target.')
    } else {
        $reader = Require-File "$platformDir/rtt-shell.exe"
        $stage = 'selecting the RTT address'
        $address = Get-RttAddress $partition $scan
        $nativeArgs = @('--device', $settings.device, '--if', $settings.interface.ToLowerInvariant(),
            '--speed', $settings.speed,
            '--out_log', 'log.txt')
        if ($address) { $nativeArgs += @('--addr', $address) }

        $stage = 'opening log.txt'
        $logPath = Join-Path $PSScriptRoot 'log.txt'
        $stamp = [DateTime]::UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", [Globalization.CultureInfo]::InvariantCulture)
        [IO.File]::AppendAllText($logPath, "`r`n--- RTT session started $stamp ---`r`n", [Text.UTF8Encoding]::new($false))
        [Console]::WriteLine("Saving RTT output to $logPath. Press Ctrl+C to stop.")
        $stage = 'reading RTT'
        & $reader @nativeArgs
        $exitCode = $LASTEXITCODE
        if ($exitCode -ne 0) { throw "J-Link RTT reader exited with code $exitCode. Log saved to $logPath." }
        [Console]::WriteLine("Log saved to $logPath")
    }
} catch {
    if ($stage -eq 'selecting the RTT address' -and $_.Exception -is [ArgumentException]) { $exitCode = 2 }
    if ($exitCode -eq 0) { $exitCode = 1 }
    [Console]::Error.WriteLine("J-Link $mode failed while ${stage}: $($_.Exception.Message)")
    if ($stage -in 'programming and verifying firmware', 'reading RTT') {
        [Console]::Error.WriteLine('Check the probe connection, target power and device/interface. Review the tool output above.')
    }
} finally {
    if ($burnWork) { Remove-Item -LiteralPath $burnWork -Recurse -Force -ErrorAction SilentlyContinue }
    if ($enteredPackage) { Pop-Location }
}

if (-not $noWait) {
    if ($mode -eq 'burn' -and $exitCode -eq 0) {
        [Console]::WriteLine('This window will close in 10 seconds.')
        Start-Sleep -Seconds 10
    } else {
        [Console]::WriteLine('Press Enter or close this window.')
        $null = [Console]::ReadLine()
    }
}
exit $exitCode
