@echo off
setlocal
pushd "%~dp0..\services\core" || exit /b 1
uv run --no-env-file --locked --inexact --offline ^
  --with alibabacloud-sts20150401==1.2.0 --with alibabacloud-tea-openapi==0.4.10 ^
  --with darabonba-core==1.0.11 --with alibabacloud-credentials==1.0.13 ^
  python -I -B -X utf8 "..\..\scripts\pnvs_login.py" --login-trial
set "result=%errorlevel%"
popd
pause
exit /b %result%
