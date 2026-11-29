@echo off
rem mcauto 一键部署入口：自动提权 -> 用 Bypass 策略跑 install.ps1 -> 出错停住不闪退
setlocal enabledelayedexpansion
chcp 65001 >nul
title mcauto 部署器

set "HERE=%~dp0"
set "PS1=%HERE%install.ps1"

if not exist "%PS1%" (
    echo [x] 找不到 install.ps1，请把整个包解压后再运行。
    pause
    exit /b 1
)

rem 是否已经是管理员
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo 需要管理员权限，正在请求提权...
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
        "Start-Process -FilePath '%~f0' -Verb RunAs -ArgumentList '%*' "
    exit /b
)

echo.
echo ================================================
echo   mcauto Windows Server 一键部署
echo   目录 C:\mcauto   面板 8412   全部默认值
echo ================================================
echo.
echo 直接回车 = 默认安装；要改参数就取消后手动跑：
echo   powershell -ExecutionPolicy Bypass -File install.ps1 -DataDir D:\mcauto -AsSystem
echo.
pause

powershell -NoProfile -ExecutionPolicy Bypass -File "%PS1%" %*
set "CODE=%errorlevel%"

echo.
if not "%CODE%"=="0" (
    echo [x] 部署失败（退出码 %CODE%），请把上面的红字发给我。
) else (
    echo [+] 部署完成。
)
echo.
echo 按任意键关闭窗口...
pause >nul
exit /b %CODE%
