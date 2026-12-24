# Muse Studio tray: runs tools\flow_bridge.py hidden, keeps it alive, brings the containers up.
# Start with run.bat. "tray.ps1 -Stop" asks the running tray to stop everything and exit.
param([switch]$Stop)

$stopName = 'Local\MuseStudioTrayStop'
if ($Stop) {
    try { [void][Threading.EventWaitHandle]::OpenExisting($stopName).Set() } catch { Write-Host 'Muse Studio tray chưa chạy.' }
    return
}

$created = $false
$mutex = New-Object Threading.Mutex($true, 'Local\MuseStudioTray', [ref]$created)
if (-not $created) { return }  # already running
$stopEvent = New-Object Threading.EventWaitHandle($false, [Threading.EventResetMode]::ManualReset, $stopName)

Add-Type -AssemblyName System.Windows.Forms, System.Drawing
. (Join-Path $PSScriptRoot 'discover.ps1')

$root = Split-Path -Parent $PSScriptRoot
$bridgeScript = Join-Path $PSScriptRoot 'flow_bridge.py'
$port = 18701
$adminUrl = 'http://127.0.0.1:18610/admin'
$logFile = Join-Path $root 'tray.log'
$outLog = Join-Path $root 'bridge.log'
$errLog = Join-Path $root 'bridge.err.log'
$startupLink = Join-Path ([Environment]::GetFolderPath('Startup')) 'Muse Studio.lnk'

$bridge = $null                 # our bridge process
$bridgeStarted = [datetime]::MinValue
$up = $false                    # containers are up
$job = $null                    # running docker command
$jobKind = ''
$jobStarted = [datetime]::MinValue
$nextDocker = [datetime]::MinValue
$desktopTried = $false
$warned = @{}                   # each warning is shown once until it clears

function Write-Log($message) {
    Add-Content -LiteralPath $logFile -Encoding UTF8 -Value ('{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $message)
}

function Show-Balloon($message) { $notify.ShowBalloonTip(5000, 'Muse Studio', $message, 'Info') }

function Show-Warning($key, $message) {
    if (-not $warned[$key]) { $warned[$key] = $true; Write-Log $message; Show-Balloon $message }
}

function Get-EnvValue($name) {
    $found = ''
    $envFile = Join-Path $root '.env'
    if (Test-Path -LiteralPath $envFile) {
        foreach ($line in Get-Content -LiteralPath $envFile -Encoding UTF8) {
            $key, $value = $line -split '=', 2
            if ($null -ne $value -and $key.Trim() -eq $name) { $found = $value.Trim().Trim('"', "'") }
        }
    }
    $found
}

function Get-PortOwners {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique
}

# True only when the listener is provably this checkout's flow_bridge.py.
function Test-OurBridge($id, $listeners) {
    $line = (Get-CimInstance Win32_Process -Filter "ProcessId=$id").CommandLine
    if (-not $line -or $line -notmatch 'flow_bridge\.py') { return $false }
    if ($line.ToLowerInvariant().Contains($bridgeScript.ToLowerInvariant())) { return $true }
    # Started with a relative path: it must accept our token. Only meaningful with a single listener.
    $token = Get-EnvValue 'FLOW_BRIDGE_TOKEN'
    if (-not $token -or $listeners -ne 1) { return $false }
    try {
        $request = [Net.WebRequest]::Create("http://127.0.0.1:$port/tray-probe")
        $request.Proxy = $null
        $request.Timeout = 3000
        $request.Headers['Authorization'] = "Bearer $token"
        $request.GetResponse().Close()
    } catch {
        $web = $_.Exception.InnerException
        return ($web -and $web.Response -and [int]$web.Response.StatusCode -eq 404)
    }
    $false
}

# Frees the port from leftover bridges of this checkout. False while anything still listens.
function Clear-Port {
    $owners = @(Get-PortOwners)
    foreach ($id in $owners) {
        if (Test-OurBridge $id $owners.Count) {
            Write-Log "stopping leftover bridge, PID $id"
            Stop-Process -Id $id -Force -ErrorAction SilentlyContinue
        } else {
            Show-Warning 'port' "Cổng $port đang bị tiến trình khác dùng (PID $id). Hãy tắt tiến trình đó."
        }
    }
    if ($owners.Count) { Start-Sleep -Milliseconds 500 }
    -not @(Get-PortOwners).Count
}

function Start-Bridge {
    if ($bridge) {
        if (-not $bridge.HasExited) { return }
        $tail = (Get-Content -LiteralPath $errLog -Tail 3 -Encoding UTF8 -ErrorAction SilentlyContinue) -join ' | '
        Write-Log "bridge exited: $tail"
        $script:bridge = $null
    }
    if (((Get-Date) - $bridgeStarted).TotalSeconds -lt 10) { return }  # no restart storm
    if (-not (Clear-Port)) { return }
    $warned.Remove('port')
    $python = Find-Python
    if (-not $python) { Show-Warning 'python' 'Không tìm thấy Python 3. Tải tại https://www.python.org/downloads/windows/'; return }
    $script:bridge = Start-Process -FilePath $python -ArgumentList "-u `"$bridgeScript`"" -WorkingDirectory $root `
        -WindowStyle Hidden -RedirectStandardOutput $outLog -RedirectStandardError $errLog -PassThru
    $script:bridgeStarted = Get-Date
    Write-Log "bridge started, PID $($bridge.Id)"
}

function Stop-Bridge {
    # Not the whole tree: that could take the user's ego lite down with it.
    if ($bridge -and -not $bridge.HasExited) { $bridge.Kill(); [void]$bridge.WaitForExit(5000) }
    $script:bridge = $null
    $script:bridgeStarted = [datetime]::MinValue
}

function Start-Docker($docker, $arguments) {
    $p = Start-Process -FilePath $docker -ArgumentList $arguments -WorkingDirectory $root -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $root 'docker.log') -RedirectStandardError (Join-Path $root 'docker.err.log') -PassThru
    $null = $p.Handle  # without this PowerShell 5.1 loses ExitCode
    $p
}

# One short step per timer tick, so the menu never freezes.
function Update-Containers {
    if ($up) { return }
    if ($job) {
        if (-not $job.HasExited) {
            if ($jobKind -eq 'check' -and ((Get-Date) - $jobStarted).TotalSeconds -gt 60) { $job.Kill() }
            return
        }
        $code = $job.ExitCode
        $script:job = $null
        if ($jobKind -eq 'up') {
            if ($code -eq 0) { $script:up = $true; Write-Log 'containers are up'; Show-Balloon 'Muse Studio đã sẵn sàng.'; return }
            $tail = (Get-Content -LiteralPath (Join-Path $root 'docker.err.log') -Tail 3 -Encoding UTF8) -join ' | '
            Show-Warning 'compose' "docker compose up thất bại: $tail"
            $script:nextDocker = (Get-Date).AddSeconds(30)
        } elseif ($code -eq 0) {
            $script:job = Start-Docker (Find-Docker) 'compose up -d'
            $script:jobKind = 'up'
        } else {
            if (-not $desktopTried) {
                $script:desktopTried = $true
                $desktop = Find-DockerDesktop
                if ($desktop) { Write-Log 'starting Docker Desktop'; Start-Process -FilePath $desktop }
                else { Show-Warning 'desktop' 'Docker chưa chạy. Hãy khởi động Docker.' }
            }
            $script:nextDocker = (Get-Date).AddSeconds(10)
        }
        return
    }
    if ((Get-Date) -lt $nextDocker) { return }
    $docker = Find-Docker
    if (-not $docker) {
        Show-Warning 'docker' 'Không tìm thấy Docker. Tải tại https://www.docker.com/products/docker-desktop/'
        $script:nextDocker = (Get-Date).AddSeconds(60)
        return
    }
    $script:job = Start-Docker $docker 'version --format {{.Server.Version}}'
    $script:jobKind = 'check'
    $script:jobStarted = Get-Date
}

function Show-Status {
    $owners = @(Get-PortOwners)
    $lines = @()
    if ($bridge -and -not $bridge.HasExited -and $owners -contains $bridge.Id) { $lines += "Bridge: đang chạy (PID $($bridge.Id), cổng $port)" }
    else { $lines += 'Bridge: chưa sẵn sàng' }
    if ($up) {
        Push-Location -LiteralPath $root
        $ps = & (Find-Docker) compose ps --all --format '{{.Name}}: {{.Status}}' 2>$null
        Pop-Location
        $lines += "Container: $($ps -join '; ')"
    } else { $lines += 'Container: đang chờ Docker' }
    if (-not (Find-EgoBrowser)) { $lines += 'ego lite: chưa cài (tải tại https://lite.ego.app/)' }
    elseif (Get-Process -Name ego -ErrorAction SilentlyContinue) { $lines += 'ego lite: đang chạy' }
    else { $lines += 'ego lite: đã cài, chưa chạy' }
    [void][Windows.Forms.MessageBox]::Show(($lines -join "`r`n"), 'Muse Studio')
}

function Set-Autostart($on) {
    if (-not $on) { Remove-Item -LiteralPath $startupLink -ErrorAction SilentlyContinue; return }
    # Shell.Application, not WScript.Shell: the latter cannot save paths outside the ANSI code page.
    [IO.File]::WriteAllBytes($startupLink, (New-Object byte[] 0))
    $folder = (New-Object -ComObject Shell.Application).NameSpace((Split-Path $startupLink))
    $link = $folder.ParseName((Split-Path $startupLink -Leaf)).GetLink
    $link.Path = Join-Path $env:SystemRoot 'System32\wscript.exe'
    $link.Arguments = '"' + (Join-Path $PSScriptRoot 'run.vbs') + '"'
    $link.WorkingDirectory = $root
    $link.Save()
}

function Stop-App {
    $timer.Stop()
    Write-Log 'stopping app'
    Show-Balloon 'Đang dừng ứng dụng...'
    if ($job -and -not $job.HasExited) { $job.Kill() }
    Stop-Bridge
    [void](Clear-Port)
    $docker = Find-Docker
    if ($docker) {
        # "stop", not "down": the container keeps its browser profiles.
        $p = Start-Docker $docker 'compose stop'
        if (-not $p.WaitForExit(60000)) { $p.Kill() }
        Write-Log "docker compose stop finished, exit $($p.ExitCode)"
    }
    $notify.Visible = $false
    $notify.Dispose()
    [Windows.Forms.Application]::Exit()
}

$notify = New-Object Windows.Forms.NotifyIcon
$iconFile = Join-Path $root 'desktop\src-tauri\icons\icon.ico'
if (Test-Path -LiteralPath $iconFile) { $notify.Icon = New-Object Drawing.Icon($iconFile) }
else { $notify.Icon = [Drawing.SystemIcons]::Application }
$notify.Text = 'Muse Studio'

$menu = New-Object Windows.Forms.ContextMenuStrip
$menu.Items.Add('Mở trang quản trị').add_Click({ Start-Process $adminUrl })
$menu.Items.Add('Xem trạng thái').add_Click({ Show-Status })
$menu.Items.Add('Khởi động lại bridge').add_Click({ Write-Log 'bridge restart requested'; Stop-Bridge; Start-Bridge })
$autostart = New-Object Windows.Forms.ToolStripMenuItem('Khởi động cùng Windows')
$autostart.Checked = Test-Path -LiteralPath $startupLink
$autostart.add_Click({
    try { Set-Autostart (-not $autostart.Checked) } catch { Write-Log "startup shortcut failed: $_"; Show-Balloon 'Không đổi được lối tắt khởi động.' }
    $autostart.Checked = Test-Path -LiteralPath $startupLink
})
[void]$menu.Items.Add($autostart)
$menu.Items.Add('Dừng ứng dụng và thoát').add_Click({ Stop-App })
$notify.ContextMenuStrip = $menu
$notify.add_DoubleClick({ Start-Process $adminUrl })
$notify.Visible = $true

$timer = New-Object Windows.Forms.Timer
$timer.Interval = 2000
$timer.add_Tick({
    try {
        if ($stopEvent.WaitOne(0)) { Stop-App; return }
        Start-Bridge
        Update-Containers
    } catch { Write-Log "error: $_" }
})

Write-Log 'tray started'
try { Start-EgoLite } catch { Write-Log "could not start ego lite: $_" }
$timer.Start()
try { [Windows.Forms.Application]::Run() }
finally { $notify.Dispose(); $mutex.ReleaseMutex() }
