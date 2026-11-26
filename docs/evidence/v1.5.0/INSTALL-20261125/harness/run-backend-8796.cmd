@echo off
cd /d D:\Chatbot\staging
set "CCP_DATA_DIR=D:\Chatbot\staging\desktop\dist-v1.5.0\smoke-20261125\data"
set "CCP_MOCK=1"
"D:\Chatbot\staging\.venv\Scripts\python.exe" -m ccp --host 127.0.0.1 --port 8796 --db "D:\Chatbot\staging\desktop\dist-v1.5.0\smoke-20261125\data\ccp.db" >> "D:\Chatbot\staging\desktop\dist-v1.5.0\smoke-20261125\backend.run.log" 2>&1
