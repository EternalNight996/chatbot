@echo off
set "TEMP=D:\Chatbot\staging\desktop\build-artifacts\temp"
set "TMP=D:\Chatbot\staging\desktop\build-artifacts\temp"
"D:\Chatbot\staging\desktop\dist-v1.5.0\Chatbot_1.5.0_x64-setup.exe" /S
echo EXIT=%ERRORLEVEL% > "D:\Chatbot\staging\docs\evidence\v1.5.0\INSTALL-20261125\nsis-install2-exit.txt"
