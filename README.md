# Chatbot staging (8788) - isolated single tree

- code / git: `D:\Chatbot\staging` (one `.git`, branch `fix/duty-p0`; no nested repo)
- start:  `powershell -NoProfile -ExecutionPolicy Bypass -File D:\Chatbot\staging\scripts\staging_start.ps1`
- stop:   `powershell -NoProfile -ExecutionPolicy Bypass -File D:\Chatbot\staging\scripts\staging_stop.ps1`
- status: `powershell -NoProfile -ExecutionPolicy Bypass -File D:\Chatbot\staging\scripts\staging_status.ps1`
- control plane: `127.0.0.1:8788` (never 8787)
- fake OneBot: `127.0.0.1:13002`
- data: `D:\Chatbot\staging\data\ccp.db` (independent DB)
- env: `D:\Chatbot\staging\config\ccp.env` is canonical; `config\staging.env` mirrors it
- service: scheduled task `Chatbot-Staging` (1-minute liveness probe / restart, 7x24)
- acceptance: 14-item isolated smoke + full pytest + deploy-gate record/verify; report to 小梦 before promoting
- production `8787/3000/3001/5099`, `D:\Chatbot\app` and `D:\Chatbot\data` must not be touched from here