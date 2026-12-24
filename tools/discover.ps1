# Locate Python, Docker and ego lite. Dot-sourced by setup.ps1 and tray.ps1.
# Order: PATH, standard install folders, registry. Resolved on every call, so upgrades keep working.

function Get-RegValue($key, $name) {
    try { $v = (Get-Item -LiteralPath $key -ErrorAction Stop).GetValue($name) } catch { return $null }
    if ($v) { return ([string]$v).Trim('"') }
}

function Get-UninstallDir($pattern) {
    $keys = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
            'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
    Get-ItemProperty $keys -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -match $pattern -and $_.InstallLocation } |
        ForEach-Object { $_.InstallLocation.Trim('"') }
}

function Get-FirstFile($paths) {
    foreach ($p in $paths) { if ($p -and (Test-Path -LiteralPath $p -PathType Leaf)) { return $p } }
}

function Get-EgoDirs {
    foreach ($hive in 'HKCU:', 'HKLM:') {
        $exe = Get-RegValue "$hive\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\ego.exe" ''
        if ($exe) { Split-Path $exe }
    }
    Get-UninstallDir '^ego \(lite\)|^ego lite'
    foreach ($base in $env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA) {
        if ($base) { Join-Path $base 'Citro Labs\ego lite\Application' }
    }
}

function Find-EgoApp { Get-FirstFile (Get-EgoDirs | ForEach-Object { Join-Path $_ 'ego.exe' }) }

function Find-EgoBrowser {
    $cmd = Get-Command ego-browser -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    $paths = @(Join-Path $env:USERPROFILE '.local\share\ego\active_version_dir\ego-browser.exe')
    foreach ($dir in Get-EgoDirs) {
        $paths += Join-Path $dir 'Current\ego-browser.exe'
        $paths += Get-ChildItem -LiteralPath $dir -Directory -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -as [version] } | Sort-Object { [version]$_.Name } -Descending |
            ForEach-Object { Join-Path $_.FullName 'ego-browser.exe' }
    }
    Get-FirstFile $paths
}

function Find-Python {
    $candidates = @()
    foreach ($name in 'python', 'py', 'python3') {
        $candidates += Get-Command $name -ErrorAction SilentlyContinue | ForEach-Object { $_.Source }
    }
    foreach ($root in 'HKCU:\SOFTWARE\Python\PythonCore', 'HKLM:\SOFTWARE\Python\PythonCore') {
        Get-ChildItem $root -ErrorAction SilentlyContinue | ForEach-Object {
            $candidates += Get-RegValue "$($_.PSPath)\InstallPath" 'ExecutablePath'
        }
    }
    foreach ($glob in "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe",
                      "$env:LOCALAPPDATA\Python\pythoncore-3*\python.exe",
                      "$env:ProgramFiles\Python3*\python.exe", "$env:SystemDrive\Python3*\python.exe") {
        $candidates += Get-ChildItem $glob -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName }
    }
    foreach ($exe in $candidates) {
        if (-not $exe) { continue }
        # Running it rejects the Microsoft Store placeholder and Python older than 3.9.
        try {
            $real = & $exe -c "import sys; sys.version_info >= (3, 9) and print(sys.executable)" 2>$null
        } catch { continue }
        if ($LASTEXITCODE -eq 0 -and $real) { return ([string]$real).Trim() }
    }
}

function Get-DockerDirs {
    Join-Path $env:ProgramFiles 'Docker\Docker'
    Get-UninstallDir '^Docker Desktop'
}

function Find-Docker {
    $cmd = Get-Command docker.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    $exe = Get-FirstFile (Get-DockerDirs | ForEach-Object { Join-Path $_ 'resources\bin\docker.exe' })
    # docker.exe needs its sibling credential helpers on PATH.
    if ($exe) { $env:PATH = (Split-Path $exe) + ';' + $env:PATH }
    $exe
}

function Find-DockerDesktop { Get-FirstFile (Get-DockerDirs | ForEach-Object { Join-Path $_ 'Docker Desktop.exe' }) }

# Starts ego lite when it is installed and not running.
function Start-EgoLite {
    $app = Find-EgoApp
    if ($app -and -not (Get-Process -Name ego -ErrorAction SilentlyContinue)) { Start-Process -FilePath $app }
}
