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
    # 明确要语音/声音
    r"想听你(?:的)?(?:声音|说话|语音)|发(?:条|个|一)?语音|来(?:条|个|段|一)?语音|"
    r"语音(?:说|回|发|条|消息|回复)|回我语音|语音回我|用语音|"
    # 用声音/口播类表达：用声音说英文、用英文说一句、念一遍给我听
    r"用声音(?:说|念|读|讲|唱|来|回|试试)|"
    r"用(?:中文|英文|英语|日文|日语|韩文|韩语|粤语|四川话|东北话|方言|普通话|台湾腔)"
    r".{0,6}(?:说|念|读|讲|唱)(?:一?[句段遍])?|"
    r"(?:说|念|读|讲|唱)(?:一)?[句段遍].{0,6}(?:给我|听听|来听听)|"
    r"说给我听|念给我听|读给我听|唱给我听|让我听听|听听你(?:的)?(?:声音|说话)|"
    # 声音本身的评价/请求
    r"声音(?:好听|好听吗|真好听|不错|好甜|好萌)|"
    r"你(?:的)?声音(?:真|好|也|挺|很)"
)
# Edge 声道名（zh-CN-XiaoxiaoNeural / en-US-AriaNeural …）。
EDGE_VOICE_RE = re.compile(r"^[a-z]{2,3}-[A-Z]{2,4}-[A-Za-z0-9]+Neural$")
# 火山 OpenSpeech 音色 id（zh_male_m191_uranus_bigtts / S_xxx）。
VOLC_TONE_RE = re.compile(r"bigtts|^S_[A-Za-z0-9_]+$", re.IGNORECASE)


def voice_intent(text: str) -> bool:
    value = str(text or "").strip()
    if not value:
        return False
    if any(word in value for word in ("语音识别", "语音转文字", "语音输入", "语音通话", "语音助手")):
        return False
    # "这个用英语怎么说" 是翻译提问，不是要语音。
    if re.search(r"(?:怎么|如何|怎样)(?:说|讲|念|读|翻译)", value):
        return False
    if VOICE_INTENT_RE.search(value):
        return True
    # 用户口径：消息里只要出现「语」，就按语音处理；
    # 是否真的发声由机器人 voice_enabled 决定，不在这里判断。
    if "语" in value:
        return True
    if re.search(r"上海话|四川话|东北话|陕西话|广东话|闽南话|客家话|方言", value):
        return True
    # 其他声音类表达。
    if re.search(r"声音|语音|嗓音|嗓子", value):
        return True
    if re.search(r"听(?:你|您)(?:说|唱|念|讲)|听听你|开口|叫一声", value):
        return True
    return False


def _clean_speech_text(text: str) -> str:
    value = str(text or "")
    value = re.sub(r"\[CQ:[^\]]+\]", " ", value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"[*_`#>]+", " ", value)
    value = re.sub(r"https?://\S+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


class VoiceService:
    EDGE_DEFAULT_VOICE = "zh-CN-XiaoxiaoNeural"
    VOLC_DEFAULT_TONE = "zh_female_vv_uranus_bigtts"
    # 火山 OpenSpeech 的资源 ID 由「音色家族」决定，不看模型名：
    # 2.0 音色只能配 seed-tts-2.0，3.0 音色（*_v3_uranus_bigtts）必须配 seed-tts-3.0，
    # 复刻音色（S_*）走 seed-icl-2.0，1.0 时代的 *_bigtts 走旧资源。
    TONE_RESOURCE = (
        (re.compile(r"_v3_.*bigtts$", re.IGNORECASE), "seed-tts-3.0"),
        (re.compile(r"^S_", re.IGNORECASE), "seed-icl-2.0"),
        (re.compile(r"uranus.*bigtts$", re.IGNORECASE), "seed-tts-2.0"),
        (re.compile(r"bigtts$", re.IGNORECASE), "volc.service_type.10029"),
    )
    # 音色无法判定家族时，才按 tts_model 推。
    RESOURCE_BY_MODEL = {
        "doubao-seed-tts-1.5": "seed-tts-1.5",
        "doubao-seed-tts-2.0": "seed-tts-2.0",
        "doubao-seed-tts-3.0": "seed-tts-3.0",
    }

    def __init__(self, settings, data_dir: str | Path) -> None:
        self.settings = settings
        self.data_dir = Path(data_dir) / "voice"

    def _cfg(self, bot: dict) -> dict:
        return (bot or {}).get("config") or {}

    def _global(self, key: str, default: str = "") -> str:
        return str(getattr(self.settings, key, default) or default).strip()

    def plan(self, bot: dict) -> dict:
        """解析本次要用的厂商与音色。

        同一层内按 voice_tone → voice_model → tts_voice 回落（机器人配置优先，
        其次全局设置），再按厂商做一次合法性校验：Edge 只认声道名，火山只认
        bigtts 音色 id。校验不过就换该厂商默认值并把原因写进 reason，
        由调用方记日志——不再静默替换成别的音色。
        """
        bcfg = self._cfg(bot)
        vendor = str(bcfg.get("voice_vendor") or self._global("tts_vendor", "edge") or "edge").lower()
        provider = "edge" if vendor == "edge" else "cloud"
        candidates = (
            bcfg.get("voice_tone"),
            bcfg.get("voice_model"),
            bcfg.get("tts_voice"),
            self._global("tts_voice"),
        )
        voice = ""
        reason = ""
        if vendor == "volcengine":
            voice = next((str(v).strip() for v in candidates if str(v or "").strip() and VOLC_TONE_RE.search(str(v))), "")
            if not voice:
                voice, reason = self.VOLC_DEFAULT_TONE, "voice_tone_missing"
        elif provider == "edge":
            voice = next((str(v).strip() for v in candidates if str(v or "").strip() and EDGE_VOICE_RE.match(str(v).strip())), "")
            if not voice:
                voice, reason = self.EDGE_DEFAULT_VOICE, "voice_not_edge"
        else:
            voice = next((str(v).strip() for v in candidates if str(v or "").strip()), "")
        # voice_model 在火山栈里是"模型名"，不是音色，不能当成本次选择。
        explicit_keys = ("voice_tone", "tts_voice") if vendor == "volcengine" else ("voice_tone", "voice_model", "tts_voice")
        explicit = next(
            (str(bcfg.get(k)).strip() for k in explicit_keys if str(bcfg.get(k) or "").strip()),
            "",
        )
        if not reason and explicit and voice != explicit:
            # 机器人里存过音色但当前厂商用不了；记下来，别再让"选了却没变"无从排查。
            reason = "voice_substituted:" + explicit
        return {"vendor": vendor, "provider": provider, "voice": voice, "reason": reason}

    def _resource_id(self, voice: str = "") -> str:
        for pattern, resource in self.TONE_RESOURCE:
            if pattern.search(str(voice or "")):
                return resource
        mapped = self.RESOURCE_BY_MODEL.get(self._global("tts_model"))
        return mapped or self._global("tts_resource_id") or "seed-tts-2.0"

    def _tone_model_mismatch(self, voice: str) -> str:
        """音色家族和所设模型版本不一致时返回提示串。"""
        model = self._global("tts_model")
        if not model or not voice:
            return ""
        tone_is_v3 = bool(re.search(r"_v3_.*bigtts$", voice, re.IGNORECASE))
        model_is_v3 = "3.0" in model
        if tone_is_v3 != model_is_v3:
            return f"tone={voice} model={model}"
        return ""

    async def _speak(self, vendor: str, provider: str, text: str, voice: str, target: Path) -> None:
        if vendor == "volcengine":
            await self._volcengine_speech(text, voice, target)
        elif provider == "cloud":
            await self._cloud_speech(text, voice, target)
        else:
            await self._edge_speech(text, voice, target)

    async def _encode(self, mp3: Path, pcm: Path, silk: Path) -> None:
        await asyncio.to_thread(self._to_pcm, mp3, pcm)
        await asyncio.to_thread(self._to_silk, pcm, silk)

    async def synthesize(self, text: str, bot: dict) -> dict:
        value = _clean_speech_text(text)
        if not value:
            return {"ok": False, "error": "empty"}
        if len(value) > 300:
            value = value[:298].rstrip() + "…"
        plan = self.plan(bot)
        vendor, provider, voice = plan["vendor"], plan["provider"], plan["voice"]
        if vendor == "volcengine":
            mismatch = self._tone_model_mismatch(voice)
            if mismatch:
                # 2.0 音色配 3.0 模型（或反之）会被服务端拒绝，先留痕再发。
                logger.warning("voice tone/model version mismatch %s", mismatch)
        if plan["reason"]:
            logger.warning(
                "voice tone unavailable bot=%s vendor=%s reason=%s voice=%s",
                (bot or {}).get("id", ""), vendor, plan["reason"], voice,
            )
        self.data_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256((vendor + "|" + voice + "|" + value).encode("utf-8")).hexdigest()[:20]
        base = self.data_dir / ("voice-" + digest)
        mp3 = base.with_suffix(".mp3")
        pcm = base.with_suffix(".pcm")
        silk = base.with_suffix(".silk")
        try:
            await self._speak(vendor, provider, value, voice, mp3)
            await self._encode(mp3, pcm, silk)
            self._prune()
            return {
                "ok": True, "path": str(silk), "provider": provider, "vendor": vendor,
                "voice": voice, "reason": plan["reason"] or None,
            }
        except Exception as exc:
            detail = (type(exc).__name__ + ": " + str(exc))[:160]
            logger.warning("voice synth failed vendor=%s voice=%s detail=%s", vendor, voice, detail, exc_info=True)
            # 火山音色失败时不要静默回退 Edge：用户会发现声音变成 XiaoXiao。
            # 宁可返回失败让调用方保留文字，也不发错音色。
            if vendor == "volcengine":
                return {"ok": False, "error": type(exc).__name__, "detail": detail, "vendor": vendor, "provider": provider, "voice": voice}
            if vendor != "edge" or voice != self.EDGE_DEFAULT_VOICE:
                try:
                    await self._edge_speech(value, self.EDGE_DEFAULT_VOICE, mp3)
                    await self._encode(mp3, pcm, silk)
                    self._prune()
                    logger.warning(
                        "voice degraded to edge default bot=%s vendor=%s wanted=%s detail=%s",
                        (bot or {}).get("id", ""), vendor, voice, detail,
                    )
                    return {
                        "ok": True, "path": str(silk), "provider": "edge", "vendor": "edge",
                        "voice": self.EDGE_DEFAULT_VOICE, "fallback": True,
                        "fallback_reason": detail, "wanted_voice": voice,
                    }
                except Exception:
                    logger.warning("voice fallback failed", exc_info=True)
            return {"ok": False, "error": type(exc).__name__, "detail": detail, "vendor": vendor, "provider": provider, "voice": voice}

    async def _edge_speech(self, text: str, voice: str, target: Path) -> None:
        import edge_tts

        rate = self._global("tts_rate", "+0%")
        communicate = edge_tts.Communicate(text, voice, rate=rate)
        await communicate.save(str(target))

    async def _volcengine_speech(self, text: str, speaker: str, target: Path) -> None:
        key = str(getattr(self.settings, "tts_volc_key", "") or "")
        if not key:
            raise RuntimeError("volc_tts_key_missing")
        speaker, dialect = self._split_dialect(speaker)
        # Seed TTS 3.0 不走 openspeech 的 unidirectional/sse，也不接受 2.0 的
        # X-Api-Resource-Id；它走 voice.cn-beijing.volces.com 的 text-to-speech
        # 路径，音色放在 URL 里，模型放在 body.model_id。
        if re.search(r"_v3_.*bigtts$", speaker, re.IGNORECASE):
            await self._volcengine_speech_v3(text, speaker, target)
            return
        resource = self._resource_id(speaker)
        headers = {
            "Content-Type": "application/json",
            "X-Api-Key": key,
            "X-Api-Resource-Id": resource,
            "X-Api-Request-Id": hashlib.sha256((text + speaker).encode("utf-8")).hexdigest(),
        }
        req_params = {
            "text": text,
            "speaker": speaker,
            "audio_params": {"format": "mp3", "speech_rate": 0},
        }
        if dialect:
            req_params["additions"] = json.dumps({"explicit_dialect": dialect}, ensure_ascii=False)
        body = {"user": {"uid": "chatbot"}, "req_params": req_params}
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

    @staticmethod
    def _split_dialect(speaker: str) -> tuple[str, str]:
        value = str(speaker or "")
        if "__" not in value:
            return value, ""
        base, dialect = value.split("__", 1)
        return base, dialect.strip()

    async def _volcengine_speech_v3(self, text: str, speaker: str, target: Path) -> None:
        from urllib.parse import quote

        key = str(getattr(self.settings, "tts_volc_key", "") or "")
        model = str(getattr(self.settings, "tts_model", "") or "doubao-seed-tts-3.0")
        if not model.startswith("doubao-seed-tts-3"):
            model = "doubao-seed-tts-3.0"
        url = (
            "https://voice.cn-beijing.volces.com/api/v3/text-to-speech/"
            + quote(speaker, safe="")
            + "/streaming"
        )
        body = {
            "model_id": model,
            "text": text,
            "output_format": {"format": "mp3", "sample_rate": 24000, "bit_rate": 64000},
        }
        chunks: list[bytes] = []
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                url,
                headers={"X-Api-Key": key, "Content-Type": "application/json"},
                json=body,
            )
            resp.raise_for_status()
            for line in resp.text.splitlines():
                if not line.strip():
                    continue
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                event = str(data.get("event") or "")
                if event == "error":
                    raise RuntimeError("volc_tts_v3:" + str(data.get("message") or data)[:160])
                audio = data.get("audio") or data.get("data")
                if audio:
                    chunks.append(base64.b64decode(audio))
        if not chunks:
            raise RuntimeError("volc_tts_v3_empty_audio")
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
        payload: dict = {"model": model, "input": text, "response_format": "mp3"}
        if voice:
            payload["voice"] = voice
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(
                base + "/audio/speech",
                headers={"Authorization": "Bearer " + key},
                json=payload,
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
