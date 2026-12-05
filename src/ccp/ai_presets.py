"""AI 厂商预设（内置/本地 vs 外部）。"""
from __future__ import annotations

PROVIDERS = [
    {
        "id": "deepseek",
        "name": "DeepSeek 深度求索",
        "group": "国内",
        "base": "https://api.deepseek.com",
        "model": "deepseek-flash",
        "models": ["deepseek-flash", "deepseek-v4-pro"],
        "key_url": "https://platform.deepseek.com/api_keys",
    },
    {
        "id": "kimi",
        "name": "Kimi（Moonshot）",
        "group": "国内",
        "base": "https://api.moonshot.cn/v1",
        "model": "kimi-k3.1-pro",
        "models": ["kimi-k3.1-pro", "kimi-k3.1-pro-highspeed", "kimi-k3", "moonshot-v1-32k"],
        "key_url": "https://platform.moonshot.cn/console/api-keys",
    },
    {
        "id": "tencent",
        "name": "腾讯 TokenHub（混元）",
        "group": "国内",
        "base": "https://api.hunyuan.cloud.tencent.com/v1",
        "model": "hunyuan-turbos-latest",
        "models": ["hunyuan-turbos-latest", "hunyuan-lite"],
        "key_url": "https://console.cloud.tencent.com/hunyuan",
    },
    {
        "id": "qwen",
        "name": "通义千问 Qwen",
        "group": "国内",
        "base": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "models": ["qwen-plus", "qwen-max", "qwen-turbo"],
        "key_url": "https://bailian.console.aliyun.com/",
    },
    {
        "id": "teamorouter",
        "name": "TeamRouter（聚合）",
        "group": "聚合",
        "base": "https://api.teamorouter.cn/v1",
        "model": "deepseek-v4-flash",
        "models": ["deepseek-v4-flash"],
        "key_url": "",
    },
    {
        "id": "claude",
        "name": "Claude（OpenAI 兼容网关）",
        "group": "海外",
        "base": "https://api.anthropic.com/v1",
        "model": "claude-sonnet-4-5",
        "models": ["claude-sonnet-4-5", "claude-opus-4-1"],
        "key_url": "https://console.anthropic.com/",
    },
    {
        "id": "openai",
        "name": "OpenAI / Codex",
        "group": "海外",
        "base": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "models": ["gpt-4o-mini", "gpt-4.1", "o4-mini"],
        "key_url": "https://platform.openai.com/api-keys",
    },
    {
        "id": "ollama",
        "name": "Ollama（本地）",
        "group": "本地",
        "base": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:7b",
        "models": ["qwen2.5:7b", "llama3.1:8b"],
        "key_url": "",
    },
    {
        "id": "ark",
        "name": "火山方舟（豆包 + DeepSeek）",
        "group": "国内",
        "base": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "deepseek-v4-flash-ga-260731",
        "models": ["deepseek-v4-flash-ga-260731", "doubao-seed-character-251128", "doubao-seed-2-1-pro-260915", "kimi-k3-1-pro-261024"],
        "key_url": "https://console.volcengine.com/ark",
    },
    {
        "id": "mengbot",
        "name": "MengBot 聚合",
        "group": "聚合",
        "base": "https://apikey.mengbot.vip/v1",
        "model": "mengbot-deepseek-flash",
        "models": ["mengbot-deepseek-flash", "glm-5.3", "mengbot-deepseek-pro"],
        "key_url": "https://apikey.mengbot.vip",
    },
    {
        "id": "custom",
        "name": "自定义",
        "group": "其他",
        "base": "",
        "model": "",
        "models": [],
        "key_url": "",
    },

]

for _p in PROVIDERS:
    base = (_p.get("base") or "").lower()
    _p["kind"] = "local" if (_p.get("id") in ("ollama",) or "127.0.0.1" in base or "localhost" in base) else "external"


def find(provider_id: str) -> dict | None:
    for p in PROVIDERS:
        if p["id"] == provider_id:
            return p
    return None
