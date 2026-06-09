"""Suno generation client.

Suno has no official public API, so this speaks the generate -> poll -> download
protocol used by the common third-party Suno API gateways (sunoapi.org-style).
Configure SUNO_API_BASE_URL and SUNO_API_KEY; downloaded audio lands in the stem
library under suno/ so it becomes normal importable material.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import requests


class SunoError(RuntimeError):
    pass


class SunoClient:
    def __init__(self, base_url: str, api_key: str, download_dir: Path):
        if not base_url or not api_key:
            raise SunoError(
                "Suno is not configured. Set SUNO_API_BASE_URL and SUNO_API_KEY in .env "
                "(any sunoapi.org-style gateway works)."
            )
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {api_key}"
        self.download_dir = download_dir
        self.download_dir.mkdir(parents=True, exist_ok=True)

    def generate(self, prompt: str, style: str = "", instrumental: bool = True,
                 title: str = "", timeout_s: float = 300.0) -> list[dict]:
        """Generate audio and download the results. Returns [{file, title, duration}, ...]."""
        payload = {
            "prompt": prompt,
            "style": style or "house",
            "title": title or prompt[:60],
            "instrumental": instrumental,
            "customMode": bool(style),
            "model": "V4_5",
            "callBackUrl": "https://example.com/noop",  # gateways require a value; we poll instead
        }
        resp = self.session.post(f"{self.base_url}/api/v1/generate", json=payload, timeout=30)
        self._raise_for_status(resp)
        task_id = (resp.json().get("data") or {}).get("taskId")
        if not task_id:
            raise SunoError(f"Unexpected generate response: {resp.text[:300]}")

        clips = self._poll(task_id, timeout_s)
        return [self._download(clip) for clip in clips]

    def _poll(self, task_id: str, timeout_s: float) -> list[dict]:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            resp = self.session.get(
                f"{self.base_url}/api/v1/generate/record-info",
                params={"taskId": task_id}, timeout=30,
            )
            self._raise_for_status(resp)
            data = resp.json().get("data") or {}
            status = data.get("status", "")
            if status in ("SUCCESS", "FIRST_SUCCESS"):
                clips = ((data.get("response") or {}).get("sunoData")) or []
                if clips:
                    return clips
            if status in ("CREATE_TASK_FAILED", "GENERATE_AUDIO_FAILED", "SENSITIVE_WORD_ERROR"):
                raise SunoError(f"Suno generation failed: {status}")
            time.sleep(5)
        raise SunoError(f"Timed out waiting for Suno task {task_id}")

    def _download(self, clip: dict) -> dict:
        url = clip.get("audioUrl") or clip.get("sourceAudioUrl") or clip.get("streamAudioUrl")
        if not url:
            raise SunoError(f"Clip has no audio URL: {clip}")
        title = clip.get("title") or clip.get("id") or "suno-clip"
        safe = re.sub(r"[^\w\- ]+", "", title).strip() or "suno-clip"
        dest = self.download_dir / f"{safe}.mp3"
        n = 1
        while dest.exists():
            n += 1
            dest = self.download_dir / f"{safe}-{n}.mp3"
        with self.session.get(url, stream=True, timeout=120) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for chunk in r.iter_content(chunk_size=65536):
                    f.write(chunk)
        return {"file": str(dest), "title": title, "duration": clip.get("duration")}

    @staticmethod
    def _raise_for_status(resp: requests.Response) -> None:
        if resp.status_code >= 400:
            raise SunoError(f"Suno API error {resp.status_code}: {resp.text[:300]}")
        body = resp.json()
        if isinstance(body, dict) and body.get("code") not in (None, 200):
            raise SunoError(f"Suno API error: {body.get('msg') or body}")
