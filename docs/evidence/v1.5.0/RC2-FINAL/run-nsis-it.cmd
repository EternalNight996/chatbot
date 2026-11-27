@echo off
set "TEMP=C:\Windows\Temp\chatbot-nsis-rc2"
set "TMP=C:\Windows\Temp\chatbot-nsis-rc2"
"D:\Chatbot\staging\desktop\dist-v1.5.0-rc2\Chatbot_1.5.0_x64-setup.exe" /S
echo EXIT=%ERRORLEVEL% > "D:\Chatbot\staging\docs\evidence\v1.5.0\RC2-FINAL\nsis-it-exit.txt"
