# wechatauto Bridge（P0 只读骨架）

独立进程，把 wechatauto 的本地微信能力暴露给 Chatbot。
不要装进 ccp sidecar，不要把 wechatauto 依赖打进 PyInstaller。

## 安装

```powershell
git clone https://github.com/fanyuantaier/wechatauto-replica vendor/wechatauto-replica
cd vendor/wechatauto-replica
python -m venv .venv
.\.venv\Scripts\pip install -e .
.\.venv\Scripts\pip install winsdk pypinyin
```

微信需已登录，且版本为 4.1.12+（当前 4.2.0.53 已实测）。

## 启动

```powershell
.\bridge.ps1
```

默认：

```text
http://127.0.0.1:19501
X-Bridge-Token: local-only
```

## 接口

- `GET /health`
- `GET /account`
- `GET /sessions?limit=20`
- `GET /messages?chat=<username>&limit=20`
- `POST /send`（P0 返回 501，P1 再开）

## 安全

- 只监听 127.0.0.1
- 必须带 token
- 只读模式默认开启
- 不驱动微信窗口
