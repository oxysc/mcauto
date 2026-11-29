@echo off
rem mcauto 启动器（Windows）
rem 用法: mcauto.cmd <命令> [参数...]   例如: mcauto.cmd search 优化 --server-only
setlocal
set "HERE=%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
if exist "%HERE%.venv\Scripts\python.exe" (
  set "PY=%HERE%.venv\Scripts\python.exe"
) else (
  set "PY=python"
)
set "PYTHONPATH=%HERE%"
"%PY%" -m mcauto.cli %*
