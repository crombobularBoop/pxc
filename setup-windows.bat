@echo off
setlocal
cd /d "%~dp0"
set "APP_NAME=PxC"
rem Old entries of earlier versions; step 4 removes exactly these and nothing else, never data.
set "OLD_LNK=PhotoCraft AI.lnk"
set "OLD_RUN=PhotoCraft ComfyUI bridge"
set "HERE=%~dp0"
set "CHECK="
set "NOMENU="
set "NOPAUSE="
:args
if "%~1"=="" goto :argsdone
if /i "%~1"=="/check" (set "CHECK=1") else if /i "%~1"=="/nomenu" (set "NOMENU=1") else if /i "%~1"=="/nopause" (set "NOPAUSE=1") else if "%~1"=="/?" (goto :usage) else (echo Unknown option: %~1& goto :usage)
shift
goto :args
:usage
echo Usage: setup-windows.bat [/check] [/nomenu] [/nopause] [/?]
echo   /check   only look: shows the steps and what each would do, changes nothing
echo   /nomenu  skips the desktop shortcut "%APP_NAME%" (step 4)
echo   /nopause does not wait for a key at the end (for scripts and the automatic install check)
echo Environment: PYTHON = the Python to use (tried first)
exit /b 1
:argsdone
echo Setup of %APP_NAME%: 1 Python, 2 virtual environment, 3 packages, 4 desktop shortcut.
if defined CHECK echo (/check: nothing is changed, the steps only say what they would do.)

echo.
echo [1/4] Python 3.10 or newer with tkinter
set "PYEXE="
rem Tested with Python 3.13 and 3.14 (3.14 brings Tk 9). PYTHON (if set) first, then the versions we know: 3.13, 3.12, 3.11, then 3.14, then 3.10
rem (allowed since 26.11. like on Linux; it gets tomli from requirements.txt); then any other.
if defined PYTHON call :try "%PYTHON%"
for %%V in (-3.13 -3.12 -3.11 -3.14 -3.10) do call :tryv %%V
for %%P in (py python "%USERPROFILE%\miniconda3\python.exe") do call :try "%%~P"
if not defined PYEXE goto :nopython
:pyfound
echo Using Python: %PYEXE%

echo.
echo [2/4] Virtual environment %HERE%.venv
set "PYRUN=%HERE%.venv\Scripts\python.exe"
set "PIPARGS="
if exist "%PYRUN%" (
    echo It exists already.
) else if defined CHECK (
    echo Would create it with %PYEXE%.
) else (
    "%PYEXE%" -m venv "%HERE%.venv"
    if exist "%PYRUN%" (echo Created.) else (goto :venvfail)
)
if not exist "%PYRUN%" goto :step3
"%PYRUN%" -c "import tkinter; r = tkinter.Tk(); r.destroy()" >nul 2>&1
if not errorlevel 1 goto :step3
echo The virtual environment cannot open a Tk window, so %PYEXE% is used directly.
set "PYRUN=%PYEXE%"
set "PIPARGS=--user"

:step3
echo.
echo [3/4] Packages from requirements.txt: pillow numpy websocket-client tkinterdnd2
if defined CHECK (
    echo Would install them with pip.
    goto :step4
)
if not exist data mkdir data
"%PYRUN%" -m pip install %PIPARGS% -r "%HERE%requirements.txt"
if errorlevel 1 goto :pipfail
rem Python writes the file, always as UTF-8 (an echo would use the console code page, 850 on German Windows, and break folder names with umlauts)
"%PYRUN%" -c "import sys, pathlib; pathlib.Path(sys.argv[1]).write_text(sys.executable, encoding='utf-8')" "%HERE%data\python.txt"
if errorlevel 1 goto :pipfail

:step4
echo.
echo [4/4] Desktop shortcut "%APP_NAME%"
if defined CHECK (
    echo Would remove the old entries of earlier versions, if there are any.
) else (
    call :cleanold
)
if defined NOMENU (
    echo Skipped by /nomenu.
    goto :finish
)
if defined CHECK (
    echo Would create the shortcut.
    goto :finish
)
"%PYRUN%" -m pccomfy shortcut

:finish
echo.
if defined CHECK (
    echo Check done, nothing was changed.
    exit /b 0
)
echo One ComfyUI custom node pack: ComfyUI-KJNodes. Its Color Match node is used by Upscale with Flux 3, by the tiles of Upscale with Flux 2 (always on) and Fibo. Without it Flux 2 is locked and the other Upscale runs cannot start.
echo Install it from the ComfyUI Manager or from https://github.com/kijai/ComfyUI-KJNodes . If you have it already, do nothing.
echo.
if defined NOMENU (
    echo Setup done. Start %APP_NAME% with the shortcut made by "python -m pccomfy shortcut".
) else (
    echo Setup done. Start %APP_NAME% with the desktop shortcut "%APP_NAME%".
)
call :waitkey
exit /b 0

:cleanold
rem Removes the old desktop shortcut (real Desktop folder, also when OneDrive moved it) and the old autostart value. Nothing else.
powershell -NoProfile -Command "$f = Join-Path ([Environment]::GetFolderPath('Desktop')) $env:OLD_LNK; if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f -Force; 'Removed the old desktop shortcut ' + $env:OLD_LNK }"
reg query "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "%OLD_RUN%" >nul 2>&1
if not errorlevel 1 (
    reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "%OLD_RUN%" /f >nul 2>&1
    if not errorlevel 1 echo Removed the old autostart entry "%OLD_RUN%".
)
rem The autostart was removed on 16.11. (start only through the shortcut). Only where it was installed (its Run value
rem "%APP_NAME%"): remove that value and the four PhotoCraft variables it set for the Windows user.
reg query "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "%APP_NAME%" >nul 2>&1
if errorlevel 1 exit /b 0
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "%APP_NAME%" /f >nul 2>&1
for %%V in (PHOTOCRAFT_CONTROL_PORT PHOTOCRAFT_CONTROL_TOKEN_FILE PHOTOCRAFT_AUTOMATION_READ_ROOT PHOTOCRAFT_AUTOMATION_WRITE_ROOT) do reg delete "HKCU\Environment" /v %%V /f >nul 2>&1
echo Removed the autostart entry "%APP_NAME%" and its PhotoCraft variables (they are gone after the next login).
exit /b 0

:waitkey
if not defined NOPAUSE pause
exit /b 0

:tryv
if defined PYEXE exit /b 0
set "CAND="
rem Python prints its path only when it is 3.10+ with tkinter. A py launcher without that version may print its list of
rem installed Pythons instead (" -3.10-64 *", the old launcher of 3.10, 26.11.): only a file that exists counts.
rem Python writes the path in the code page cmd reads it with: the console's, or Windows' own when there is no console.
rem Printed the usual way, a Python under C:\Users\Joerg-with-umlaut came back garbled in a console window and "did
rem not exist" (29.11.); chcp 65001 instead fails where there is no console (the install matrix).
for /f "usebackq delims=" %%I in (`py %~1 -c "import sys, tkinter, ctypes; k = ctypes.windll.kernel32; cp = 'cp%%d' %% (k.GetConsoleOutputCP() or k.GetACP()); sys.version_info >= (3, 10) and sys.stdout.buffer.write(sys.executable.encode(cp, 'replace') + b'\n')" 2^>nul`) do set "CAND=%%I"
if defined CAND if exist "%CAND%" set "PYEXE=%CAND%"
exit /b 0

:try
if defined PYEXE exit /b 0
"%~1" -c "import sys, tkinter; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "PYEXE=%~1"
exit /b 0

:nopython
echo Python 3.10 or newer with tkinter was not found.
if defined CHECK (
    echo Would offer to install Python 3.13 from python.org with winget, for this Windows user only.
    goto :finish
)
rem The offer (user 8.11.): winget installs the official python.org Python 3.13 for this user only (no admin rights,
rem tkinter included), after a Y. Without winget, after N, or unattended (/nopause): the download page and three steps.
if defined NOPAUSE goto :pymanual
where winget >nul 2>&1
if errorlevel 1 goto :pymanual
echo.
echo Setup can install it now: the official Python 3.13 from python.org, for this Windows user only
echo (no admin rights needed), with winget. Answering Y accepts the Python license:
echo https://docs.python.org/3/license.html
choice /c YN /m "Install Python 3.13 now"
if errorlevel 2 goto :pymanual
winget install --exact --id Python.Python.3.13 --source winget --scope user --silent --accept-package-agreements --accept-source-agreements
rem winget's exit code is not reliable here (it is non-zero when Python is there already): look for the new Python itself.
rem It is not in this window's PATH yet, so try the folder the per-user installer uses.
call :try "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
call :tryv -3.13
if defined PYEXE goto :pyfound
echo Python was not found after the installation.
goto :pymanual

:pymanual
echo.
echo Install Python yourself, it takes two minutes:
echo   1. On the page that opens, download "Windows installer (64-bit)" of Python 3.13.
echo   2. Run it and keep the default options (tcl/tk stays ticked).
echo   3. Then double-click setup-windows.bat again.
echo Page: https://www.python.org/downloads/windows/
if not defined NOPAUSE start "" "https://www.python.org/downloads/windows/"
call :waitkey
exit /b 1

:venvfail
echo The virtual environment could not be created with %PYEXE%. Check the messages above.
call :waitkey
exit /b 1

:pipfail
echo pip install failed. Check the messages above.
call :waitkey
exit /b 1
