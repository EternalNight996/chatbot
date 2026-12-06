"""音色解析：机器人配置 > 全局配置，且不得静默换成别的音色。

回归 v1.8.98 的「选了音色但发出来还是小晓」：
- 机器人级 tts_voice 被全局值覆盖；
- 火山没拿到 voice_tone 时把 Edge 声道名当 speaker；
- 任意合成失败都静默降级成 Edge 默认音色且返回 ok=True。
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from ccp.services.voice import VoiceService


def settings(**overrides) -> SimpleNamespace:
    base = dict(
        tts_vendor="edge",
        tts_voice="zh-CN-XiaoxiaoNeural",
        tts_rate="+0%",
        tts_model="tts-1",
        tts_base="",
        tts_key="",
        tts_volc_key="",
        tts_resource_id="seed-tts-2.0",
        llm_base="",
        llm_key="",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


class Probe(VoiceService):
    """把三个厂商的真实网络调用换成记录。"""

    def __init__(self, cfg, data_dir: Path, *, fail: str = "") -> None:
        super().__init__(cfg, data_dir)
        self.calls: list[tuple[str, str]] = []
        self.fail = fail

    async def _edge_speech(self, text, voice, target):
        if self.fail == "edge":
            raise RuntimeError("edge_boom")
        self.calls.append(("edge", voice))
        Path(target).write_bytes(b"mp3")

    async def _volcengine_speech(self, text, speaker, target):
        if self.fail == "volcengine":
            raise RuntimeError("volc_tts_45000001:quota")
        self.calls.append(("volcengine", speaker))
        Path(target).write_bytes(b"mp3")

    async def _cloud_speech(self, text, voice, target):
        if self.fail == "cloud":
            raise RuntimeError("cloud_boom")
        self.calls.append(("cloud", voice))
        Path(target).write_bytes(b"mp3")

    @staticmethod
    def _to_pcm(mp3, pcm):
        pass

    @staticmethod
    def _to_silk(pcm, silk):
        Path(silk).write_bytes(b"silk")

    def _prune(self):
        pass


def bot(**config) -> dict:
    return {"id": "bot-a", "config": config}


def test_bot_tone_wins_over_global(tmp_path):
    svc = Probe(settings(tts_vendor="edge", tts_voice="zh-CN-XiaoxiaoNeural"), tmp_path)
    plan = svc.plan(bot(voice_vendor="volcengine", voice_model="doubao-seed-tts-2.0",
                        voice_tone="zh_male_m191_uranus_bigtts"))
    assert plan["vendor"] == "volcengine"
    assert plan["voice"] == "zh_male_m191_uranus_bigtts"
    assert plan["reason"] == ""


def test_bot_level_tts_voice_is_honored(tmp_path):
    """曾经被全局 settings.tts_voice 覆盖。"""
    svc = Probe(settings(tts_vendor="edge", tts_voice="zh-CN-XiaoxiaoNeural"), tmp_path)
    assert svc.plan(bot(tts_voice="zh-CN-YunxiNeural"))["voice"] == "zh-CN-YunxiNeural"


def test_volcengine_falls_back_to_global_tone(tmp_path):
    """火山没下发 voice_tone，但全局音色是合法 bigtts id。"""
    svc = Probe(settings(tts_vendor="volcengine", tts_voice="zh_female_xiaohe_uranus_bigtts"), tmp_path)
    plan = svc.plan(bot(voice_vendor="volcengine", voice_model="doubao-seed-tts-2.0"))
    assert plan["voice"] == "zh_female_xiaohe_uranus_bigtts"
    assert plan["reason"] == ""


def test_volcengine_without_tone_is_reported(tmp_path):
    """全局音色还是 Edge 声道名时必须报原因，而不是拿它当 speaker 硬发。"""
    svc = Probe(settings(tts_vendor="volcengine", tts_voice="zh-CN-XiaoxiaoNeural"), tmp_path)
    plan = svc.plan(bot(voice_vendor="volcengine", voice_model="doubao-seed-tts-2.0"))
    assert plan["voice"] == VoiceService.VOLC_DEFAULT_TONE
    assert plan["reason"] == "voice_tone_missing"


def test_stale_volc_tone_on_edge_vendor_is_rejected(tmp_path):
    svc = Probe(settings(tts_vendor="edge", tts_voice="zh-CN-XiaoxiaoNeural"), tmp_path)
    plan = svc.plan(bot(voice_vendor="edge", voice_tone="zh_male_m191_uranus_bigtts"))
    assert plan["voice"] == "zh-CN-XiaoxiaoNeural"
    assert plan["reason"] == "voice_substituted:zh_male_m191_uranus_bigtts"


def test_cloud_voice_passes_through(tmp_path):
    svc = Probe(settings(tts_vendor="custom"), tmp_path)
    plan = svc.plan(bot(voice_vendor="custom", tts_voice="alloy"))
    assert plan["provider"] == "cloud"
    assert plan["voice"] == "alloy"


@pytest.mark.asyncio
async def test_chinese_text_keeps_chosen_voice(tmp_path):
    """中文文本不再被强制改回小晓。"""
    svc = Probe(settings(tts_vendor="edge", tts_voice="th-TH-PremwadeeNeural"), tmp_path)
    result = await svc.synthesize("你好呀", bot())
    assert result["ok"] is True
    assert result["voice"] == "th-TH-PremwadeeNeural"
    assert svc.calls == [("edge", "th-TH-PremwadeeNeural")]


@pytest.mark.asyncio
async def test_failure_reports_what_was_wanted(tmp_path, caplog):
    svc = Probe(settings(tts_vendor="volcengine", tts_volc_key="k",
                         tts_voice="zh_male_m191_uranus_bigtts"), tmp_path, fail="volcengine")
    result = await svc.synthesize("在的", bot(voice_vendor="volcengine",
                                             voice_tone="zh_male_m191_uranus_bigtts"))
    assert result["ok"] is True and result["fallback"] is True
    assert result["voice"] == VoiceService.EDGE_DEFAULT_VOICE
    assert result["wanted_voice"] == "zh_male_m191_uranus_bigtts"
    assert "quota" in result["fallback_reason"]
    assert "voice degraded to edge default" in caplog.text


@pytest.mark.asyncio
async def test_no_second_fallback_when_already_default(tmp_path):
    svc = Probe(settings(), tmp_path, fail="edge")
    result = await svc.synthesize("在的", bot())
    assert result["ok"] is False
    assert result["error"] == "RuntimeError"
    assert svc.calls == []


def test_resource_id_follows_tone_family(tmp_path):
    """资源 ID 由音色家族决定：2.0 只能配 seed-tts-2.0，3.0 必须配 seed-tts-3.0。"""
    svc = Probe(settings(tts_model="doubao-seed-tts-3.0", tts_resource_id="seed-tts-2.0"), tmp_path)
    assert svc._resource_id("zh_female_vv_uranus_bigtts") == "seed-tts-2.0"
    assert svc._resource_id("multi_female_stokie_v3_uranus_bigtts") == "seed-tts-3.0"
    assert svc._resource_id("zh_male_m191_v3_uranus_bigtts") == "seed-tts-3.0"
    assert svc._resource_id("S_abc123def") == "seed-icl-2.0"
    assert svc._resource_id("zh_male_beijingxiaoye_emo_v2_mars_bigtts") == "volc.service_type.10029"


def test_resource_id_falls_back_when_tone_unknown(tmp_path):
    svc = Probe(settings(tts_model="doubao-seed-tts-3.0", tts_resource_id="seed-tts-9.9"), tmp_path)
    assert svc._resource_id("") == "seed-tts-3.0"      # 按模型推
    svc2 = Probe(settings(tts_model="tts-1", tts_resource_id="seed-tts-9.9"), tmp_path)
    assert svc2._resource_id("alloy") == "seed-tts-9.9"  # 再回落显式配置


def test_tone_model_mismatch_is_reported(tmp_path):
    svc = Probe(settings(tts_model="doubao-seed-tts-3.0"), tmp_path)
    assert "model=doubao-seed-tts-3.0" in svc._tone_model_mismatch("zh_female_vv_uranus_bigtts")
    assert svc._tone_model_mismatch("multi_female_stokie_v3_uranus_bigtts") == ""
    assert svc._tone_model_mismatch("") == ""

def test_global_voice_used_when_bot_has_no_override(tmp_path):
    """机器人没配过音色时，回落到全局设置而不是代码默认。"""
    svc = Probe(settings(tts_vendor="edge", tts_voice="zh-CN-YunxiNeural"), tmp_path)
    assert svc.plan(bot())["voice"] == "zh-CN-YunxiNeural"


def test_autoreply_strips_resolved_default_voice():
    """resolve_config 会把默认 tts_voice 写进 cfg，音色判定必须只用机器人原配置。"""
    from types import SimpleNamespace

    from ccp.config_layers import resolve_config
    from ccp.services.autoreply import AutoReply

    raw = bot(voice_vendor="volcengine", voice_tone="zh_male_m191_uranus_bigtts")
    resolved = resolve_config(raw)
    assert resolved["tts_voice"] == "zh-CN-XiaoxiaoNeural"  # 默认值混进来了

    helper = SimpleNamespace(_raw_bot_config=AutoReply._raw_bot_config)
    overrides = AutoReply._voice_overrides(helper, raw)
    assert overrides == {"voice_vendor": "volcengine", "voice_tone": "zh_male_m191_uranus_bigtts"}
    assert "tts_voice" not in overrides

def test_tones_api_reports_generation():
    """前端按版本筛音色，接口必须给出真实世代。"""
    from ccp.api.routes import _tone_version

    assert _tone_version("zh_female_vv_uranus_bigtts") == "2.0"
    assert _tone_version("multi_female_stokie_v3_uranus_bigtts") == "3.0"
    assert _tone_version("zh_male_beijingxiaoye_emo_v2_mars_bigtts") == "1.0"
