# Chatbot staging (8788) - isolated from production

- start: powershell -NoProfile -ExecutionPolicy Bypass -File D:\Chatbot\staging\app\scripts\staging_start.ps1
- stop:  powershell -NoProfile -ExecutionPolicy Bypass -File D:\Chatbot\staging\app\scripts\staging_stop.ps1
- status: powershell -NoProfile -ExecutionPolicy Bypass -File D:\Chatbot\staging\app\scripts\staging_status.ps1
- fake OneBot: 127.0.0.1:3013
- data: D:\Chatbot\staging\data (independent DB)
- code: D:\Chatbot\staging\app (branch fix/deploy-gate-state)
- acceptance: 14-item isolated smoke + P0 tests + restart-preserves-state test; report to 小梦 before promoting.
- production 8787/3000/3001/5099 must not be touched from here.
