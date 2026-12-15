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

function Confirm-Boot($Address, [int]$Size, $Digest) {
    $boot = Join-Path $burnWork 'installed-boot'
    $read = "SaveBin `"$boot`", $Address, 0x$($Size.ToString('x'))`nqc`n"
    [IO.File]::WriteAllText($scriptPath, $read, [Text.UTF8Encoding]::new($false))
    $report = @(& $commander @nativeArgs)
    $report | ForEach-Object { [Console]::WriteLine($_) }
    if ($LASTEXITCODE -ne 0) { throw 'Could not read BOOT.' }
    $serials = @(foreach ($line in $report) {
        if ($line -match '^S/N:\s*([1-9][0-9]*)\s*$') { $Matches[1] }
    })
    if ($serials.Count -ne 1) { throw 'Cannot identify one J-Link probe. No firmware programmed.' }
    if (-not [IO.File]::Exists($boot) -or ([IO.FileInfo]::new($boot)).Length -ne $Size -or
        (Get-BytesDigest ([IO.File]::ReadAllBytes($boot))) -ne $Digest) {
        throw 'APP-only requires a matching BOOT. Use the full package first.'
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
        $stage = 'checking firmware files'
        if (-not $commands.StartsWith("qc`n")) { throw 'Invalid download.jlink.' }
        $commands = $commands.Substring(3)
        if ($commands.StartsWith("// BOOT unavailable`n")) {
            throw 'Cannot verify APP-only BOOT binding. Use a matching full package.'
        }
        $bootAddress = $null
        if ($commands -match '^// BOOT (0x[0-9a-f]+) ([1-9][0-9]*) ([0-9a-f]{64})\n') {
            $bootAddress, $bootSize, $bootDigest = $Matches[1], $Matches[2], $Matches[3]
            $commands = $commands.Substring($Matches[0].Length)
        }
        while ($commands -match '^// SHA256 ([0-9a-f]{64}) ([0-9]+) ([A-Za-z0-9_.-]+)\n') {
            $file = Require-File $Matches[3]
            $copy = Join-Path $burnWork $Matches[3]
            [IO.File]::Copy($file, $copy)
            if (([IO.FileInfo]::new($copy)).Length -ne [long]$Matches[2] -or
                (Get-BytesDigest ([IO.File]::ReadAllBytes($copy))) -ne $Matches[1]) {
                throw "Changed $file. Extract a fresh copy of this package."
            }
            $commands = $commands.Substring($Matches[0].Length)
        }
        if ($commands.StartsWith('//')) { throw 'Invalid download.jlink.' }
        $commands = $commands.Replace('loadfile "', 'loadfile "' + $burnWork + [IO.Path]::DirectorySeparatorChar)
        if ($bootAddress) {
            $stage = 'checking installed BOOT'
            $serial = Confirm-Boot $bootAddress $bootSize $bootDigest
            $nativeArgs = @('-SelectEmuBySN', $serial) + $nativeArgs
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
