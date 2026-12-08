"""Optional speech-to-text client (OpenAI-compatible audio transcription)."""
from __future__ import annotations

import os
from pathlib import Path


class ASRClient:
    def __init__(self) -> None:
        self.api_base = os.environ.get("CCP_ASR_API_BASE", "").rstrip("/")
        self.api_key = os.environ.get("CCP_ASR_API_KEY", "")
        self.model = os.environ.get("CCP_ASR_MODEL", "whisper-1")
        self.language = os.environ.get("CCP_ASR_LANGUAGE", "zh")

    @property
    def available(self) -> bool:
        return bool(self.api_base and self.api_key)

    async def transcribe(self, path: str) -> str:
        if not self.available:
            return ""
        import httpx

        p = Path(path)
        if not p.is_file():
            return ""
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                with p.open("rb") as fh:
                    resp = await client.post(
                        self.api_base + "/audio/transcriptions",
                        headers={"Authorization": "Bearer " + self.api_key},
                        files={"file": (p.name, fh, "audio/wav")},
                        data={"model": self.model, "language": self.language},
                    )
                if resp.status_code != 200:
                    return ""
                data = resp.json()
                return str(data.get("text") or "").strip()
        except Exception:
            return ""
