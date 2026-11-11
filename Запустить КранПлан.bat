@echo off
chcp 65001 >nul
setlocal EnableExtensions DisableDelayedExpansion
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONIOENCODING=utf-8"
set "APP_ROOT=%~dp0"
if exist "%APP_ROOT%runtime\python.exe" goto portable
set "PYTHONPATH=%APP_ROOT%05_src"
if exist "%APP_ROOT%.venv\Scripts\python.exe" goto local_venv
where py >nul 2>&1
if not errorlevel 1 goto system_py
where python >nul 2>&1
if errorlevel 1 (
  echo Python runtime not found. Use the portable build or install Python 3.12.
  exit /b 1
)
python "%APP_ROOT%05_src\main.py" %*
set "CP_EXIT_CODE=%ERRORLEVEL%"
goto done

:system_py
py -3.12 "%APP_ROOT%05_src\main.py" %*
set "CP_EXIT_CODE=%ERRORLEVEL%"
goto done

:local_venv
"%APP_ROOT%.venv\Scripts\python.exe" "%APP_ROOT%05_src\main.py" %*
set "CP_EXIT_CODE=%ERRORLEVEL%"
goto done

:portable
for %%D in (K L M N P Q R S T U V W X Y Z) do if not exist %%D:\ goto use_drive_%%D
goto portable_short_or_junction
:use_drive_K
set "CP_DRIVE=K:"
goto mapped
:use_drive_L
set "CP_DRIVE=L:"
goto mapped
:use_drive_M
set "CP_DRIVE=M:"
goto mapped
:use_drive_N
set "CP_DRIVE=N:"
goto mapped
:use_drive_P
set "CP_DRIVE=P:"
goto mapped
:use_drive_Q
set "CP_DRIVE=Q:"
goto mapped
:use_drive_R
set "CP_DRIVE=R:"
goto mapped
:use_drive_S
set "CP_DRIVE=S:"
goto mapped
:use_drive_T
set "CP_DRIVE=T:"
goto mapped
:use_drive_U
set "CP_DRIVE=U:"
goto mapped
:use_drive_V
set "CP_DRIVE=V:"
goto mapped
:use_drive_W
set "CP_DRIVE=W:"
goto mapped
:use_drive_X
set "CP_DRIVE=X:"
goto mapped
:use_drive_Y
set "CP_DRIVE=Y:"
goto mapped
:use_drive_Z
set "CP_DRIVE=Z:"
:mapped
if /I "%CRANEPLAN_DISABLE_SUBST%"=="1" goto portable_short_or_junction
subst %CP_DRIVE% "%APP_ROOT%"
if errorlevel 1 goto portable_short_or_junction
set "PYTHONPATH=%CP_DRIVE%\app\05_src"
"%CP_DRIVE%\runtime\python.exe" "%CP_DRIVE%\app\05_src\main.py" %*
set "CP_EXIT_CODE=%ERRORLEVEL%"
subst %CP_DRIVE% /d
goto done

:portable_short_or_junction
set "CP_TARGET=%APP_ROOT:~0,-1%"
for %%I in ("%APP_ROOT%.") do set "CP_SHORT=%%~sI"
if /I not "%CP_SHORT%"=="%CP_TARGET%" if exist "%CP_SHORT%\runtime\python.exe" goto short_ready
set "CP_LINK_BASE=%USERPROFILE%\.craneplan-launch"
if not exist "%CP_LINK_BASE%\." mkdir "%CP_LINK_BASE%" >nul 2>&1
if not exist "%CP_LINK_BASE%\." goto portable_direct
for /L %%N in (1,1,20) do call :try_junction
goto portable_direct

:try_junction
set "CP_LINK=%CP_LINK_BASE%\run-%RANDOM%-%RANDOM%"
if exist "%CP_LINK%" exit /b 0
mklink /J "%CP_LINK%" "%CP_TARGET%" >nul 2>&1
if not errorlevel 1 goto junction_ready
exit /b 0

:short_ready
set "PYTHONPATH=%CP_SHORT%\app\05_src"
"%CP_SHORT%\runtime\python.exe" "%CP_SHORT%\app\05_src\main.py" %*
set "CP_EXIT_CODE=%ERRORLEVEL%"
goto done

:junction_ready
set "PYTHONPATH=%CP_LINK%\app\05_src"
"%CP_LINK%\runtime\python.exe" "%CP_LINK%\app\05_src\main.py" %*
set "CP_EXIT_CODE=%ERRORLEVEL%"
rmdir "%CP_LINK%" >nul 2>&1
goto done

:portable_direct
set "PYTHONPATH=%APP_ROOT%app\05_src"
"%APP_ROOT%runtime\python.exe" "%APP_ROOT%app\05_src\main.py" %*
set "CP_EXIT_CODE=%ERRORLEVEL%"
:done
endlocal & exit /b %CP_EXIT_CODE%
