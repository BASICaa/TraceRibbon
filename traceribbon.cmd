@echo off
setlocal
if not defined TRACERIBBON_PYTHON if defined FLOWPILOT_PYTHON set "TRACERIBBON_PYTHON=%FLOWPILOT_PYTHON%"
if not defined TRACERIBBON_PYTHON if defined CONDA_PREFIX if exist "%CONDA_PREFIX%\python.exe" set "TRACERIBBON_PYTHON=%CONDA_PREFIX%\python.exe"
if not defined TRACERIBBON_PYTHON set "TRACERIBBON_PYTHON=python"
"%TRACERIBBON_PYTHON%" -I -B "%~dp0flowpilot_core\commands.py" %*
exit /b %errorlevel%
