# First-time setup. Run through setup.bat. -EnvOnly only creates or completes .env.
param([switch]$EnvOnly)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'discover.ps1')

function New-Secret {
    $bytes = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    -join ($bytes | ForEach-Object { $_.ToString('x2') })
}

# Creates .env if missing and fills empty secrets. Existing values are kept; secrets are never printed.
function Initialize-Env {
    $envFile = Join-Path $root '.env'
    if (-not (Test-Path -LiteralPath $envFile)) {
        Copy-Item -LiteralPath (Join-Path $root '.env.example') -Destination $envFile
        Write-Host 'Đã tạo .env từ .env.example.'
    }
    $text = [IO.File]::ReadAllText($envFile)
    $changed = $false
    foreach ($item in @(@('MUSE2API_KEY', 'm2a_'), @('FLOW_BRIDGE_TOKEN', ''))) {
        $name, $prefix = $item
        $found = [regex]::Matches($text, "(?m)^[ \t]*$name[ \t]*=([^\r\n]*)")
        $value = ''
        if ($found.Count) { $value = $found[$found.Count - 1].Groups[1].Value.Trim().Trim('"', "'") }
        # The sample key from .env.example is public: treat it as unset.
        if ($value -and $value -ne 'm2a_your_secret_admin_key_here') { Write-Host "$name đã có, giữ nguyên."; continue }
        $line = "$name=$prefix$(New-Secret)"
        if ($found.Count) {
            $last = $found[$found.Count - 1]
            $text = $text.Remove($last.Index, $last.Length).Insert($last.Index, $line)
        } else {
            if ($text -and -not $text.EndsWith("`n")) { $text += "`n" }
            $text += "$line`n"
        }
        $changed = $true
        Write-Host "Đã sinh $name ngẫu nhiên."
    }
    if ($changed) { [IO.File]::WriteAllText($envFile, $text, (New-Object Text.UTF8Encoding($false))) }
}

if ($EnvOnly) { Initialize-Env; exit 0 }

Write-Host '== Kiểm tra phần mềm cần thiết =='
$missing = @()
$docker = Find-Docker
if (-not $docker) {
    $missing += 'Chưa cài Docker Desktop. Tải tại https://www.docker.com/products/docker-desktop/'
} else {
    $ErrorActionPreference = 'Continue'
    & $docker version --format '{{.Server.Version}}' *> $null
    $running = $LASTEXITCODE -eq 0
    & $docker compose version *> $null
    $compose = $LASTEXITCODE -eq 0
    $ErrorActionPreference = 'Stop'
    if (-not $compose) { $missing += 'Docker thiếu plugin "compose". Cập nhật Docker Desktop: https://www.docker.com/products/docker-desktop/' }
    elseif (-not $running) { $missing += 'Docker đã cài nhưng chưa chạy. Mở Docker Desktop, đợi báo "Engine running" rồi chạy lại setup.bat.' }
    else { Write-Host "Docker: $docker" }
}
$python = Find-Python
if ($python) { Write-Host "Python: $python" }
else { $missing += 'Chưa cài Python 3.9 trở lên. Tải tại https://www.python.org/downloads/windows/' }
$ego = Find-EgoBrowser
if ($ego) { Write-Host "ego-browser: $ego" }
elseif (Find-EgoApp) { $missing += 'Đã cài ego lite nhưng chưa có ego-browser. Mở ego lite, làm xong phần thiết lập ban đầu (hoặc cập nhật tại https://lite.ego.app/).' }
else { $missing += 'Chưa cài ego lite. Tải tại https://lite.ego.app/' }

if ($missing.Count) {
    Write-Host ''
    Write-Host 'Còn thiếu:'
    $missing | ForEach-Object { Write-Host " - $_" }
    exit 1
}

Write-Host '== Tạo .env =='
Initialize-Env

Write-Host '== Build và chạy container (lần đầu có thể mất nhiều phút) =='
Set-Location -LiteralPath $root
$ErrorActionPreference = 'Continue'  # docker writes progress to stderr
& $docker compose up -d --build
if ($LASTEXITCODE -ne 0) { Write-Host 'docker compose thất bại, xem lỗi ở trên.'; exit 1 }

Start-Process -FilePath (Join-Path $env:SystemRoot 'System32\wscript.exe') -ArgumentList ('//nologo "' + (Join-Path $PSScriptRoot 'run.vbs') + '"')

Write-Host @'

== Đã xong. Các bước làm tay ==
1. Chuyển từ máy cũ: chọn "Dừng ứng dụng và thoát" ở biểu tượng khay hệ thống,
   chép thư mục data\ của máy cũ đè vào thư mục dự án, rồi chạy run.bat.
2. Mở ego lite, tạo các profile (ví dụ flow_01) và đăng nhập Google Flow trong từng profile.
   Không dùng profile mặc định.
3. Mở http://127.0.0.1:18610/admin (khóa đăng nhập là MUSE2API_KEY trong .env),
   vào phần tài khoản Flow và tick các profile muốn dùng.
Từ lần sau chỉ cần chạy run.bat.
'@
