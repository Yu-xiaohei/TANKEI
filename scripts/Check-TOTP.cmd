@echo off
setlocal
pushd "%~dp0..\services\core" || exit /b 1
uv run --no-env-file --locked --inexact --offline python -I -B "..\..\scripts\authenticator_trial.py" --check
set "result=%errorlevel%"
popd
pause
exit /b %result%
