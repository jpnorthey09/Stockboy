@echo off
echo Setting up Git repository for stockboy...

REM Set Git path
set GIT_PATH=%LOCALAPPDATA%\GitHubDesktop\app-3.5.2\resources\app\git\mingw64\bin\git.exe

REM Initialize git repository
echo Initializing Git repository...
"%GIT_PATH%" init

REM Add all files
echo Adding files to Git...
"%GIT_PATH%" add .

REM Make initial commit
echo Making initial commit...
"%GIT_PATH%" commit -m "Initial commit: AI-powered stock analysis system"

echo.
echo Git repository initialized successfully!
echo.
echo Next steps:
echo 1. Create a new repository on GitHub
echo 2. Add remote origin: "%GIT_PATH%" remote add origin https://github.com/YOUR_USERNAME/stockboy.git
echo 3. Push to GitHub: "%GIT_PATH%" push -u origin main
echo.
pause
