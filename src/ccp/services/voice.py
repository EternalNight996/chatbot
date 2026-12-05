"""文字转 QQ 语音：Edge TTS / OpenAI 兼容 TTS + SILK 编码。"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import re
import subprocess
import time
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

VOICE_INTENT_RE = re.compile(
    r"想听你(?:的)?(?:声音|说话|语音)|发(?:条|个|一)?语音|来(?:条|个)?语音|"
    r"语音(?:说|回|发)|用语音|说给我听|念给我听|读给我听|声音(?:好听|听听)"
)


def voice_intent(text: str) -> bool:
    value = str(text or "").strip()
    if not value:
        return False
    if "语音识别" in value or "语音转文字" in value:
        return False
    return bool(VOICE_INTENT_RE.search(value))


def _clean_speech_text(text: str) -> str:
    value = str(text or "")
    value = re.sub(r"\[CQ:[^\]]+\]", " ", value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"[*_`#>]+", " ", value)
    value = re.sub(r"https?://\S+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


class VoiceService:
    def __init__(self, settings, data_dir: str | Path) -> None:
        self.settings = settings
        self.data_dir = Path(data_dir) / "voice"

    def _cfg(self, bot: dict) -> dict:
        return (bot or {}).get("config") or {}

    async def synthesize(self, text: str, bot: dict) -> dict:
        value = _clean_speech_text(text)
        if not value:
            return {"ok": False, "error": "empty"}
        if len(value) > 300:
            value = value[:298].rstrip() + "…"
        # 机器人有下发快照时优先使用；否则继承全局配置。
        bcfg = self._cfg(bot)
        vendor = str(bcfg.get("voice_vendor") or getattr(self.settings, "tts_vendor", "edge") or "edge").lower()
        provider = "edge" if vendor == "edge" else "cloud"
        voice = str((bcfg.get("voice_tone") or getattr(self.settings, "tts_voice", "")) if vendor != "edge" else bcfg.get("voice_model")) or str(getattr(self.settings, "tts_voice", "zh-CN-XiaoxiaoNeural") or "zh-CN-XiaoxiaoNeural")
        if provider == "edge" and re.search(r"[\u4e00-\u9fff]", value) and not voice.lower().startswith("zh"):
            voice = "zh-CN-XiaoxiaoNeural"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256((provider + "|" + voice + "|" + value).encode("utf-8")).hexdigest()[:20]
        base = self.data_dir / ("voice-" + digest)
        mp3 = base.with_suffix(".mp3")
        pcm = base.with_suffix(".pcm")
        silk = base.with_suffix(".silk")
        try:
            if vendor == "volcengine":
                await self._volcengine_speech(value, voice, mp3)
            elif provider == "cloud":
                await self._cloud_speech(value, voice, mp3)
            else:
                await self._edge_speech(value, voice, mp3)
            await asyncio.to_thread(self._to_pcm, mp3, pcm)
            await asyncio.to_thread(self._to_silk, pcm, silk)
            self._prune()
            return {"ok": True, "path": str(silk), "provider": provider, "voice": voice}
        except Exception as exc:
            logger.warning("voice synth failed provider=%s: %s", provider, type(exc).__name__, exc_info=True)
            if provider == "edge" and voice != "zh-CN-XiaoxiaoNeural":
                try:
                    await self._edge_speech(value, "zh-CN-XiaoxiaoNeural", mp3)
                    await asyncio.to_thread(self._to_pcm, mp3, pcm)
                    await asyncio.to_thread(self._to_silk, pcm, silk)
                    self._prune()
                    return {"ok": True, "path": str(silk), "provider": "edge", "voice": "zh-CN-XiaoxiaoNeural", "fallback": True}
                except Exception:
                    logger.warning("voice fallback failed", exc_info=True)
            if provider == "cloud":
                try:
                    await self._edge_speech(value, "zh-CN-XiaoxiaoNeural", mp3)
                    await asyncio.to_thread(self._to_pcm, mp3, pcm)
                    await asyncio.to_thread(self._to_silk, pcm, silk)
                    self._prune()
                    return {"ok": True, "path": str(silk), "provider": "edge", "voice": "zh-CN-XiaoxiaoNeural", "fallback": True}
                except Exception:
                    logger.warning("cloud->edge fallback failed", exc_info=True)
            return {"ok": False, "error": type(exc).__name__, "provider": provider}

    async def _edge_speech(self, text: str, voice: str, target: Path) -> None:
        import edge_tts

        rate = str(getattr(self.settings, "tts_rate", "+0%") or "+0%")
        communicate = edge_tts.Communicate(text, voice, rate=rate)
        await communicate.save(str(target))

    async def _volcengine_speech(self, text: str, speaker: str, target: Path) -> None:
        key = str(getattr(self.settings, "tts_volc_key", "") or "")
        if not key:
            raise RuntimeError("volc_tts_key_missing")
        resource = str(getattr(self.settings, "tts_resource_id", "seed-tts-2.0") or "seed-tts-2.0")
        headers = {
            "Content-Type": "application/json",
            "X-Api-Key": key,
            "X-Api-Resource-Id": resource,
            "X-Api-Request-Id": hashlib.sha256((text + speaker).encode("utf-8")).hexdigest(),
        }
        body = {
            "user": {"uid": "chatbot"},
            "req_params": {
                "text": text,
                "speaker": speaker,
                "audio_params": {"format": "mp3", "speech_rate": 0},
            },
        }
        chunks: list[bytes] = []
        async with httpx.AsyncClient(timeout=60.0) as client:
            async with client.stream("POST", "https://openspeech.bytedance.com/api/v3/tts/unidirectional/sse", headers=headers, json=body) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        data = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    code = data.get("code", 0)
                    if code not in (0, 20000000):
                        raise RuntimeError("volc_tts_" + str(code) + ":" + str(data.get("message", ""))[:120])
                    if data.get("data"):
                        chunks.append(base64.b64decode(data["data"]))
        if not chunks:
            raise RuntimeError("volc_tts_empty_audio")
        target.write_bytes(b"".join(chunks))

    async def _cloud_speech(self, text: str, voice: str, target: Path) -> None:
        base = str(getattr(self.settings, "tts_base", "") or "").rstrip("/")
        key = str(getattr(self.settings, "tts_key", "") or "")
        model = str(getattr(self.settings, "tts_model", "") or "tts-1")
        # 已接入厂商复用语言模型的凭据；自定义才用独立 TTS Key/Base。
        if not base and str(getattr(self.settings, "tts_vendor", "")) in {"volcengine", "mengbot"}:
            base = str(getattr(self.settings, "llm_base", "") or "").rstrip("/")
        if not key and str(getattr(self.settings, "tts_vendor", "")) in {"volcengine", "mengbot"}:
            key = str(getattr(self.settings, "llm_key", "") or "")
        if not base or not key:
            raise RuntimeError("tts_cloud_not_configured")
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(
                base + "/audio/speech",
                headers={"Authorization": "Bearer " + key},
                json={"model": model, "voice": voice, "input": text, "response_format": "mp3"},
            )
            resp.raise_for_status()
            if not resp.content:
                raise RuntimeError("tts_empty_audio")
            target.write_bytes(resp.content)

    @staticmethod
    def _to_pcm(mp3: Path, pcm: Path) -> None:
        import imageio_ffmpeg

        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        subprocess.run(
            [ffmpeg, "-y", "-i", str(mp3), "-ar", "24000", "-ac", "1", "-f", "s16le", str(pcm)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    @staticmethod
    def _to_silk(pcm: Path, silk: Path) -> None:
        import pilk

        pilk.SilkEncoder(pcm_rate=24000, silk_rate=24000).encode(str(pcm), str(silk), tencent=True)

    def _prune(self) -> None:
        try:
            files = sorted(self.data_dir.glob("voice-*"), key=lambda p: p.stat().st_mtime, reverse=True)
            for path in files[80:]:
                path.unlink(missing_ok=True)
        except Exception:
            logger.debug("voice prune failed", exc_info=True)
