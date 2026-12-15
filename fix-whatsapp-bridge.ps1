# Repair the WhatsApp bridge when it is stuck on a locked Chromium profile.
#
# Symptom in olive_hub.err / bridge.err:
#   Error: The browser is already running for ...\session9\session-olive-hub
#   EBUSY: resource busy or locked, unlink '...\CrashpadMetrics-active.pma'
# and /health keeps answering "starting" forever.
#
# The bridge may be running elevated, in which case Olive cannot stop it.
# Run this script as Administrator (it re-launches itself if it is not):
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File fix-whatsapp-bridge.ps1
#
# It stops the bridge and its Chromium children, clears the stale profile
# locks, starts a fresh bridge, and waits for /health to report a real state.
# Nothing is deleted except the lock files; the WhatsApp login in the profile
# is kept, so no new QR scan is normally needed.

$ErrorActionPreference = 'Stop'

$root    = 'C:\Users\Geggais and Rick\Documents\Codex\olive_assist_v2'
$bridge  = Join-Path $root 'whatsapp-bridge'
$envFile = Join-Path $root '.env'
$log     = Join-Path $root 'fix-whatsapp-bridge.log'

function Write-Log([string]$message, [string]$level = 'info') {
    $line = '{0:yyyy-MM-dd HH:mm:ss}  [{1}] {2}' -f (Get-Date), $level, $message
    Write-Host $line
    Add-Content -LiteralPath $log -Value $line -Encoding utf8
}

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($id)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if (-not (Test-Admin)) {
    Write-Log 'not elevated: relaunching as Administrator (accept the prompt)' 'warn'
    try {
        Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList @(
            '-NoProfile', '-ExecutionPolicy', 'Bypass',
            '-File', ('"{0}"' -f $PSCommandPath)
        )
        exit 0
    } catch {
        Write-Log "elevation was refused or failed: $($_.Exception.Message)" 'error'
        Write-Log 'right-click fix-whatsapp-bridge.ps1 and choose "Run as administrator"' 'error'
        exit 1
    }
}

function Get-Env([string]$name, [string]$fallback = '') {
    if (-not (Test-Path -LiteralPath $envFile)) { return $fallback }
    foreach ($line in Get-Content -LiteralPath $envFile) {
        if ($line -match ('^\s*' + [regex]::Escape($name) + '\s*=\s*(.*)$')) {
            return $Matches[1].Trim()
        }
    }
    return $fallback
}

$port    = Get-Env 'WHATSAPP_BRIDGE_PORT' '3015'
$session = Get-Env 'WHATSAPP_BRIDGE_SESSION' 'session9'
$token   = Get-Env 'WHATSAPP_BRIDGE_TOKEN' ''
$url     = Get-Env 'WHATSAPP_BRIDGE_URL' ("http://127.0.0.1:{0}" -f $port)
$profile = Join-Path $bridge (Join-Path $session 'session-olive-hub')

Write-Log "bridge port=$port session=$session profile=$profile"

# 1. Stop whatever listens on the bridge port (the wedged node process).
$stopped = @()
foreach ($conn in (Get-NetTCPConnection -LocalPort ([int]$port) -State Listen -ErrorAction SilentlyContinue)) {
    $procId = $conn.OwningProcess
    try {
        $proc = Get-Process -Id $procId -ErrorAction Stop
        Write-Log "stopping $($proc.ProcessName) (PID $procId) on port $port"
        Stop-Process -Id $procId -Force -ErrorAction Stop
        $stopped += $procId
    } catch {
        Write-Log "could not stop PID $procId : $($_.Exception.Message)" 'warn'
    }
}
if (-not $stopped) { Write-Log 'nothing was listening on the bridge port' }

# 2. Stop Chromium instances that hold this profile. Match the command line
#    so the user's normal Chrome windows are left alone.
foreach ($chrome in (Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" -ErrorAction SilentlyContinue)) {
    if ($chrome.CommandLine -and $chrome.CommandLine -like "*$profile*") {
        try {
            Write-Log "stopping Chromium (PID $($chrome.ProcessId)) using the bridge profile"
            Stop-Process -Id $chrome.ProcessId -Force -ErrorAction Stop
        } catch {
            Write-Log "could not stop Chromium $($chrome.ProcessId): $($_.Exception.Message)" 'warn'
        }
    }
}

Start-Sleep -Seconds 3
if (Get-NetTCPConnection -LocalPort ([int]$port) -State Listen -ErrorAction SilentlyContinue) {
    Write-Log "port $port is still in use; close the process shown with: netstat -ano | findstr :$port" 'error'
    exit 1
}
Write-Log "port $port is free"

# 3. Clear the stale profile locks (keep the login itself).
if (Test-Path -LiteralPath $profile) {
    foreach ($name in 'SingletonLock', 'SingletonCookie', 'SingletonSocket',
                      'DevToolsActivePort', 'lockfile', 'CrashpadMetrics-active.pma') {
        $target = Join-Path $profile $name
        if (Test-Path -LiteralPath $target) {
            try {
                Remove-Item -LiteralPath $target -Force -ErrorAction Stop
                Write-Log "removed $name"
            } catch {
                Write-Log "could not remove $name : $($_.Exception.Message)" 'warn'
            }
        }
    }
} else {
    Write-Log "profile directory does not exist yet: $profile (a QR scan will be needed)"
}

# 4. Start a fresh bridge and wait for a real status.
Write-Log 'starting the bridge'
& (Join-Path $root 'start-whatsapp-bridge.ps1')

$headers = @{}
if ($token) { $headers['X-Bridge-Token'] = $token }
$deadline = (Get-Date).AddSeconds(150)
$status = ''
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 3
    try {
        $health = Invoke-RestMethod -Uri ($url.TrimEnd('/') + '/health') -Headers $headers -TimeoutSec 5
        $status = [string]$health.status
        Write-Log ("health: status=$status qrAvailable=$($health.qrAvailable)")
        if ($status -eq 'ready') { break }
        if ($status -eq 'qr') {
            Write-Log 'the bridge needs a QR scan: open whatsapp-bridge\qr.png or the bridge log' 'warn'
            break
        }
        if ($status -eq 'error') {
            Write-Log ("bridge reported an error: {0}" -f $health.lastError) 'error'
            break
        }
    } catch {
        Write-Log "health not answering yet: $($_.Exception.Message)" 'warn'
    }
}

switch ($status) {
    'ready' { Write-Log 'SUCCESS: WhatsApp bridge is ready; ask Olive to send a message' }
    'qr'    { Write-Log 'ACTION NEEDED: scan the QR code with WhatsApp > Linked devices' 'warn' }
    'error' { Write-Log 'FAILED: see the error above and bridge.err' 'error'; exit 1 }
    default {
        Write-Log 'TIMED OUT waiting for the bridge; check whatsapp-bridge\bridge.err' 'error'
        exit 1
    }
}
exit 0
