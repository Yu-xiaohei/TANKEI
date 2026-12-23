@echo off
setlocal
pushd "%~dp0..\.." || exit /b 1
set "lab=output\test_a09\dotnet\bin\Tankei.MuseBle\release\Tankei.MuseBle.exe"
if not exist "%lab%" (
  echo Build the TANKEI A-09 tool first. See scripts\muse-ble\README.md.
  popd
  pause
  exit /b 2
)
echo TANKEI - Muse discovery only. No account pairing.
"%lab%" --name-check
if errorlevel 1 (
  popd
  pause
  exit /b 4
)
echo Open Muse on your main phone.
choice /C YN /M "Start 120-second discovery"
if not "%errorlevel%"=="1" (
  popd
  exit /b 0
)
"%lab%" --discover
set "result=%errorlevel%"
popd
pause
exit /b %result%
