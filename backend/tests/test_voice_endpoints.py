"""
Tests for PitWall Voice Radio endpoints (zero Google Cloud credits):
1. Supabase Bearer JWT auth enforcement on /api/voice/status, /transcribe, /synthesize.
2. Markdown stripping for natural Race Engineer TTS output.
3. /api/voice/synthesize streaming MP3 audio via open-source edge-tts.
4. /api/voice/transcribe handling Groq Whisper uploads, empty files, and missing-key fallback.
"""

from __future__ import annotations

from starlette.testclient import TestClient

from backend.app.main import app
from backend.app.voice.router import strip_markdown_for_speech

client = TestClient(app)


def test_voice_endpoints_require_auth():
    assert client.get("/api/voice/status").status_code == 401
    assert client.post("/api/voice/synthesize", json={"text": "Box box"}).status_code == 401
    assert (
        client.post(
            "/api/voice/transcribe",
            files={"file": ("radio.webm", b"fake-audio-bytes", "audio/webm")},
        ).status_code
        == 401
    )


def test_voice_status_reports_no_google_credits_required(auth_header):
    res = client.get("/api/voice/status", headers=auth_header)
    assert res.status_code == 200
    body = res.json()
    assert body["tts_neural_available"] is True
    assert body["google_credits_required"] is False
    assert body["default_voice"] == "en-GB-RyanNeural"


def test_strip_markdown_for_speech_cleans_formatting():
    raw = "**Copy that!** Check [OpenF1](https://api.openf1.org) `v_race_results`.\n```sql\nSELECT *;\n```\n- P1 **Kimi Antonelli**."
    cleaned = strip_markdown_for_speech(raw)
    assert "**" not in cleaned
    assert "`" not in cleaned
    assert "https://" not in cleaned
    assert "SELECT *" not in cleaned
    assert "Copy that!" in cleaned
    assert "Kimi Antonelli" in cleaned


def test_voice_synthesize_streams_mp3_audio(auth_header, monkeypatch):
    class _FakeCommunicate:
        def __init__(self, text, voice, rate=None):
            self.text = text
            self.voice = voice

        async def stream(self):
            yield {"type": "audio", "data": b"ID3\x03\x00"}
            yield {"type": "audio", "data": b"fake-mp3-frames"}

    monkeypatch.setattr("backend.app.voice.router.edge_tts.Communicate", _FakeCommunicate)

    res = client.post(
        "/api/voice/synthesize",
        json={"text": "**Copy that**, Verstappen carried 264.2 km/h apex speed."},
        headers=auth_header,
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("audio/mpeg")
    assert res.content.startswith(b"ID3")


def test_voice_transcribe_via_groq_and_validation(auth_header, monkeypatch):
    # Empty file rejected cleanly
    empty_res = client.post(
        "/api/voice/transcribe",
        files={"file": ("empty.webm", b"", "audio/webm")},
        headers=auth_header,
    )
    assert empty_res.status_code == 400

    # Mock Groq Whisper endpoint cleanly
    class _FakeHttpResp:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"text": "Compare Verstappen and Norris through Copse at 2024 Silverstone"}

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, **kwargs):
            assert url.endswith("/audio/transcriptions")
            return _FakeHttpResp()

    monkeypatch.setattr("backend.app.voice.router._has_faster_whisper", lambda: False)
    monkeypatch.setattr(
        "backend.app.voice.router.get_groq_config",
        lambda: {"api_key": "gsk_test", "base_url": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-120b"},
    )
    monkeypatch.setattr("backend.app.voice.router.httpx.AsyncClient", _FakeAsyncClient)

    ok_res = client.post(
        "/api/voice/transcribe",
        files={"file": ("radio.webm", b"webm-audio-data", "audio/webm")},
        headers=auth_header,
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["provider"] == "groq_whisper"
    assert "Copse" in ok_res.json()["text"]

    # When no backend key/model exists, fails cleanly with 503
    monkeypatch.setattr(
        "backend.app.voice.router.get_groq_config",
        lambda: {"api_key": "", "base_url": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-120b"},
    )
    unavail = client.post(
        "/api/voice/transcribe",
        files={"file": ("radio.webm", b"webm-audio-data", "audio/webm")},
        headers=auth_header,
    )
    assert unavail.status_code == 503
