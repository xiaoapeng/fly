# Bound both interpreter discovery and execution on the Windows command line.
param([string]$scope, [string]$root)
$forward = @($args | Select-Object -Skip 1)
$clock = [System.Diagnostics.Stopwatch]::StartNew()
$env:FLY_DOCTOR_DEADLINE = [DateTimeOffset]::UtcNow.AddSeconds(24).ToUnixTimeSeconds()

# Keep the wrapper alive on Ctrl+C so it can return 130 and reap its child.
# Python receives the same console event and cleans its temporary workspace.
Add-Type -TypeDefinition @'
using System;
public static class FlyDoctorConsole {
    public static volatile bool Interrupted;
    public static void Watch() {
        Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs input) {
            Interrupted = true;
            input.Cancel = true;
        };
    }
}
'@
[FlyDoctorConsole]::Watch()

function Wait-Program($process, [double]$untilSeconds) {
    while ($clock.Elapsed.TotalSeconds -lt $untilSeconds -and -not [FlyDoctorConsole]::Interrupted) {
        if ($process.WaitForExit(50)) { return $true }
    }
    return $process.HasExited
}

function Join-Arguments($values) {
    return (($values | ForEach-Object {
        '"' + ($_ -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"'
    }) -join ' ')
}

function Start-Program($name, $values, [bool]$quiet) {
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $name
    $info.Arguments = Join-Arguments $values
    $info.UseShellExecute = $false
    $info.RedirectStandardOutput = $quiet
    $info.RedirectStandardError = $quiet
    return [System.Diagnostics.Process]::Start($info)
}

function Stop-Program($process) {
    if ($null -ne $process -and -not $process.HasExited) {
        & "$env:SystemRoot\System32\taskkill.exe" /T /F /PID $process.Id 2>$null | Out-Null
    }
}

$hints = @($env:FLY_PYTHON)
if ($scope -eq 'sdk') { $hints += Join-Path $root '.venv\Scripts\python.exe' }
$hints += @('python3', 'python')
if ($scope -eq 'app') {
    $storedFile = Join-Path $root '.fly-root'
    $stored = if (Test-Path -LiteralPath $storedFile -PathType Leaf) { Get-Content -LiteralPath $storedFile -TotalCount 1 }
    foreach ($hint in @($env:FLY_ROOT, (Join-Path $root 'fly'), $stored)) {
        if ($hint) {
            if (-not [System.IO.Path]::IsPathRooted($hint)) { $hint = Join-Path $root $hint }
            $hints += Join-Path $hint '.venv\Scripts\python.exe'
        }
    }
}
$python = $null
foreach ($hint in $hints) {
    if (-not $hint) { continue }
    $probe = $null
    try {
        $candidate = Get-Command -Name $hint -CommandType Application -ErrorAction Stop | Select-Object -First 1
        $probe = Start-Program $candidate.Source @('-I', '-B', '-c', 'import sys; sys.exit(sys.version_info < (3, 8))') $true
        if (Wait-Program $probe ($clock.Elapsed.TotalSeconds + 1.5)) {
            if ($probe.ExitCode -eq 0) { $python = $candidate.Source; break }
        } elseif (-not [FlyDoctorConsole]::Interrupted) {
            [Console]::Error.WriteLine("[UNVERIFIED] Python startup probe did not respond: $hint")
        }
    } catch {
        continue
    } finally {
        Stop-Program $probe
    }
    if ([FlyDoctorConsole]::Interrupted) { exit 130 }
}
if (-not $python) {
    [Console]::Error.WriteLine('[FAIL] Python 3.8 or later is required. Install Python or set FLY_PYTHON to a working interpreter.')
    exit 1
}

$process = $null
$status = 130
try {
    $command = if ($scope -eq 'sdk') {
        @('-B', (Join-Path $root 'tools\python\doctor.py'))
    } else {
        @('-B', (Join-Path $root 'tools\python\setup_fly.py'), '--build', 'doctor')
    }
    $process = Start-Program $python ($command + $forward) $false
    $finished = Wait-Program $process 26
    if ([FlyDoctorConsole]::Interrupted) {
        $null = $process.WaitForExit(1200)
    } elseif ($finished) {
        $status = $process.ExitCode
    } else {
        [Console]::Error.WriteLine('[UNVERIFIED] FLY doctor exceeded its startup or diagnostic deadline.')
        $status = 1
    }
} finally {
    Stop-Program $process
}
exit $status
