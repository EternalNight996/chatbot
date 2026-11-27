@echo off
cd /d D:\Chatbot\staging-rc1-build
set "PYTHONPATH=D:\Chatbot\staging-rc1-build\src"
set "CCP_DATA_DIR=D:\Chatbot\staging\desktop\dist-v1.5.0\smoke-20261125\data-rc1-final"
set "CCP_SCHEMA_DIR=D:\Chatbot\staging-rc1-build\schema"
set "CCP_MOCK=1"
"D:\Chatbot\staging\.venv\Scripts\python.exe" -m ccp --host 127.0.0.1 --port 8796 --db "D:\Chatbot\staging\desktop\dist-v1.5.0\smoke-20261125\data-rc1-final\ccp.db" >> "D:\Chatbot\staging\desktop\dist-v1.5.0\smoke-20261125\backend-rc1-final.log" 2>&1
