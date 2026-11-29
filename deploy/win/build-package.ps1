# 把 mcauto 打成 Windows Server 一键部署 zip
#
#   .\build-package.ps1                       # 输出 dist\mcauto-win-<version>.zip
#   .\build-package.ps1 -Version 1.1.0        # 指定版本号
#   .\build-package.ps1 -KeepStage             # 保留 _stage 方便排查
#
# 包内结构（解压后双击 Setup-Mcauto.cmd 即可）：
#   Setup-Mcauto.cmd
#   install.ps1
#   README-WINSERVER.md
#   source\mcauto\...            ← Python 源码，pip install source[web]
#   source\pyproject.toml
#   source\requirements.txt
#
# 注意：不要用 Get-Content/Set-Content 处理源文件（PS 5.1 会按 GBK 读坏 UTF-8），
# 本脚本只用 Copy-Item / Compress-Archive。

[CmdletBinding()]
param(
    [string]$Version = "",
    [string]$OutputDir = "",
    [switch]$KeepStage
)

$ErrorActionPreference = "Continue"

function Say($text, $kind = "info") {
    switch ($kind) {
        "ok"   { Write-Host $text -ForegroundColor Green }
        "warn" { Write-Host $text -ForegroundColor Yellow }
        "bad"  { Write-Host $text -ForegroundColor Red }
        "step" { Write-Host ""; Write-Host $text -ForegroundColor Cyan }
        default { Write-Host $text }
    }
}

$deployWin = $PSScriptRoot                                  # mcauto\deploy\win\
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)  # mcauto\（上两级）
# 兼容"把 deploy\win 整个拷到别处跑"的情况：一路往上找含 mcauto\__init__.py 的目录
if (-not (Test-Path (Join-Path $root "mcauto\__init__.py"))) {
    $probe = $PSScriptRoot
    for ($i = 0; $i -lt 4; $i++) {
        $probe = Split-Path -Parent $probe
        if ($probe -and (Test-Path (Join-Path $probe "mcauto\__init__.py"))) { $root = $probe; break }
    }
}
if (-not (Test-Path (Join-Path $root "mcauto\__init__.py"))) {
    Say "找不到 mcauto\__init__.py，请在 mcauto 仓库里运行本脚本（当前 root=$root）。" "bad"
    exit 1
}

# ---- 版本号：优先参数，其次 mcauto\__init__.py 里的 __version__ ----
if (-not $Version) {
    $initPy = Join-Path $root "mcauto\__init__.py"
    $text = [System.IO.File]::ReadAllText($initPy, [System.Text.Encoding]::UTF8)
    $m = [regex]::Match($text, '__version__\s*=\s*"([^"]+)"')
    if ($m.Success) { $Version = $m.Groups[1].Value } else { $Version = "0.0.0" }
}
Say "版本：$Version" "step"

if (-not $OutputDir) { $OutputDir = Join-Path $root "dist" }
$stage = Join-Path $OutputDir "_stage"
$zipName = "mcauto-win-$Version.zip"
$zipPath = Join-Path $OutputDir $zipName

Say "准备输出目录：$OutputDir" "step"
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
if (Test-Path $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $stage | Out-Null

# ---- 1. 复制运行脚本 ----
Say "复制部署脚本" "step"
foreach ($f in @("install.ps1", "README-WINSERVER.md")) {
    $src = Join-Path $deployWin $f
    if (-not (Test-Path $src)) { Say "缺少 $f" "bad"; exit 1 }
    Copy-Item -LiteralPath $src -Destination (Join-Path $stage $f)
    Say "  + $f"
}

# ---- 2. 复制 Python 源码（只拷包内需要的，排除缓存/产物） ----
Say "复制源码" "step"
$srcPkg = Join-Path $root "mcauto"
$dstPkg = Join-Path $stage "source\mcauto"
New-Item -ItemType Directory -Force -Path $dstPkg | Out-Null

$copied = 0
Get-ChildItem -LiteralPath $srcPkg -Filter "*.py" -File | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $dstPkg $_.Name)
    $copied++
}
Say "  + $copied 个 .py"

foreach ($f in @("pyproject.toml", "requirements.txt", "README.md")) {
    $src = Join-Path $root $f
    if (Test-Path $src) {
        Copy-Item -LiteralPath $src -Destination (Join-Path $stage "source\$f")
        Say "  + $f"
    }
}

# 包内附 Linux 部署件，一份包两边都能用
$deploySrc = Join-Path $root "deploy"
if (Test-Path $deploySrc) {
    $dstDeploy = Join-Path $stage "source\deploy"
    New-Item -ItemType Directory -Force -Path $dstDeploy | Out-Null
    Get-ChildItem -LiteralPath $deploySrc -File | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $dstDeploy $_.Name)
    }
    Say "  + deploy\（Linux 侧 systemd/install.sh）"
}

# ---- 3. 生成 Setup-Mcauto.cmd（BOM 无关，纯 ASCII，避免中文编码问题） ----
Say "生成 Setup-Mcauto.cmd" "step"
$cmd = @'
@echo off
setlocal
title mcauto - Windows Server setup
cd /d "%~dp0"

echo ============================================================
echo  mcauto  Minecraft server automation - Windows Server setup
echo ============================================================
echo.

net session >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Administrator rights are required.
    echo         Right-click Setup-Mcauto.cmd - "Run as administrator".
    echo.
    pause
    exit /b 1
)

where powershell >nul 2>&1
if errorlevel 1 (
    echo [ERROR] powershell.exe not found.
    pause
    exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set RC=%ERRORLEVEL%

echo.
if "%RC%"=="0" (
    echo [OK] Setup finished. Open the panel URL printed above.
) else (
    echo [FAILED] exit code %RC% - see the messages above.
)
echo.
pause
exit /b %RC%
'@
# cmd 文件用 CRLF + ASCII，双击才稳
$cmdPath = Join-Path $stage "Setup-Mcauto.cmd"
[System.IO.File]::WriteAllText($cmdPath, ($cmd -replace "`r?`n", "`r`n"), [System.Text.Encoding]::ASCII)
Say "  + Setup-Mcauto.cmd"

# ---- 4. 给 install.ps1 补 UTF-8 BOM（PS 5.1 否则按 GBK 读中文会报语法错） ----
Say "校正编码（.ps1 需要 BOM）" "step"
$psPath = Join-Path $stage "install.ps1"
$bytes = [System.IO.File]::ReadAllBytes($psPath)
if ($bytes.Length -lt 3 -or $bytes[0] -ne 0xEF -or $bytes[1] -ne 0xBB -or $bytes[2] -ne 0xBF) {
    $bom = [byte[]](0xEF, 0xBB, 0xBF)
    [System.IO.File]::WriteAllBytes($psPath, ($bom + $bytes))
    Say "  + 已加 BOM"
} else {
    Say "  · 已有 BOM"
}
# 中文弯引号在 PS 5.1 里是字符串定界符，必须挡在包外
$psText = [System.IO.File]::ReadAllText($psPath, [System.Text.Encoding]::UTF8)
$curly = 0
foreach ($ch in @([char]0x201C, [char]0x201D, [char]0x2018, [char]0x2019)) {
    if ($psText.Contains([string]$ch)) { $curly++ }
}
if ($curly -gt 0) { Say "  ! install.ps1 里还有中文弯引号，PS 5.1 会解析失败" "bad"; exit 1 }

# ---- 5. 打 zip ----
Say "打包" "step"
if (Test-Path $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
Compress-Archive -Path (Join-Path $stage "*") -DestinationPath $zipPath -CompressionLevel Optimal
$sizeMB = [math]::Round((Get-Item -LiteralPath $zipPath).Length / 1MB, 2)
Say "  $zipPath（$sizeMB MB）" "ok"

if (-not $KeepStage) {
    Remove-Item -LiteralPath $stage -Recurse -Force
} else {
    Say "  保留解压目录：$stage" "warn"
}

# ---- 6. 打印清单 ----
Say "包内文件" "step"
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::OpenRead($zipPath)
$zip.Entries | Sort-Object FullName | ForEach-Object {
    "  {0,-46} {1,8:N1} KB" -f $_.FullName, ($_.Length / 1KB)
}
$zip.Dispose()

Say ""
Say "完成。拷到 Windows Server 上，解压后右键 Setup-Mcauto.cmd 以管理员身份运行。" "ok"
