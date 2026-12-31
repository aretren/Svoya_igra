@echo off
setlocal
cd /d "%~dp0"

if exist "Efir.exe" (
  Efir.exe
  goto done
)
if exist ".runtime-3.14.9\python.exe" goto portable

rem Prefer a suitable existing Python installation, without installing anything.
where py >nul 2>nul
if not errorlevel 1 (
  py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,9) else 1)" >nul 2>nul
  if not errorlevel 1 goto pylauncher
)
where python >nul 2>nul
if not errorlevel 1 (
  python -c "import sys; sys.exit(0 if sys.version_info >= (3,9) else 1)" >nul 2>nul
  if not errorlevel 1 goto syspython
)

echo First launch: preparing a private, portable Python runtime.
echo Internet is required once. Nothing will be installed system-wide.
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; $a=$env:PROCESSOR_ARCHITEW6432; if(-not $a){$a=$env:PROCESSOR_ARCHITECTURE}; switch($a){'AMD64'{$arch='amd64';$hash='3c01d7cfc666f746a6f064f60fb2156ab0ec464d3d738ab796371a46a9bb24a2'} 'ARM64'{$arch='arm64';$hash='a8212664f7622ebc0cb0f9a42d7beee36cebedab97ff47c6bba668cfd85b676d'} 'x86'{$arch='win32';$hash='812d1d1f23016ac72752f5c5ee67ffc86252507ff21405554f21e03cbe2ee6ee'} default{throw 'Unsupported Windows architecture'}}; $root=(Get-Location).Path; $id=[Guid]::NewGuid().ToString('N'); $zip=Join-Path ([System.IO.Path]::GetTempPath()) ('efir-runtime-'+$id+'.zip'); $stage=Join-Path $root ('.runtime-stage-'+$id); try{[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri ('https://www.python.org/ftp/python/3.14.9/python-3.14.9-embed-'+$arch+'.zip') -OutFile $zip; if((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $hash){throw 'Runtime checksum mismatch. No downloaded code was executed.'}; Expand-Archive -LiteralPath $zip -DestinationPath $stage; Add-Content -LiteralPath (Join-Path $stage 'python314._pth') -Value '..' -Encoding ASCII; Move-Item -LiteralPath $stage -Destination (Join-Path $root '.runtime-3.14.9')}finally{if(Test-Path -LiteralPath $zip){Remove-Item -LiteralPath $zip -Force};if(Test-Path -LiteralPath $stage){Remove-Item -LiteralPath $stage -Recurse -Force}}"
if errorlevel 1 (
  echo Runtime setup failed. Check your Internet connection and try again.
  echo You can also install Python from https://www.python.org/downloads/
  goto done
)

:portable
".runtime-3.14.9\python.exe" server.py --open
goto done

:pylauncher
py -3 server.py --open
goto done

:syspython
python server.py --open
goto done

:done
pause
