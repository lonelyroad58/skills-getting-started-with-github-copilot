from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import src.app as app_module
from src.video_processing import build_srt, find_moments


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    upload_dir = tmp_path / "uploads"
    clip_dir = tmp_path / "clips"
    upload_dir.mkdir()
    clip_dir.mkdir()
    monkeypatch.setattr(app_module, "UPLOAD_DIR", upload_dir)
    monkeypatch.setattr(app_module, "CLIP_DIR", clip_dir)
    monkeypatch.setattr(app_module, "VIDEOS", {})
    return TestClient(app_module.app)


def test_upload_accepts_a_supported_video(client: TestClient) -> None:
    response = client.post(
        "/api/videos",
        files={"file": ("example.mp4", b"video-data", "video/mp4")},
    )

    assert response.status_code == 200
    assert response.json()["filename"] == "example.mp4"
    assert response.json()["status"] == "uploaded"


def test_upload_rejects_an_unsupported_file(client: TestClient) -> None:
    response = client.post(
        "/api/videos",
        files={"file": ("notes.txt", b"not a video", "text/plain")},
    )

    assert response.status_code == 400
    assert "MP4" in response.json()["detail"]


def test_process_does_not_require_an_openai_key(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    upload = client.post(
        "/api/videos",
        files={"file": ("example.mp4", b"video-data", "video/mp4")},
    )
    video_id = upload.json()["video_id"]

    monkeypatch.setattr(app_module, "extract_audio", lambda *_args: None)
    monkeypatch.setattr(
        app_module,
        "_transcribe_audio",
        lambda *_args: {
            "segments": [{"start": 0.0, "end": 10.0, "text": "Important idea"}]
        },
    )
    monkeypatch.setattr(app_module, "probe_duration", lambda *_args: 10.0)
    monkeypatch.setattr(
        app_module,
        "find_moments",
        lambda *_args: [
            {
                "start": 0.0,
                "end": 10.0,
                "title": "Interesting moment 1",
                "reason": "The transcript uses the word important.",
            }
        ],
    )

    def fake_create_clip(*_args: object) -> None:
        clip_path = app_module.CLIP_DIR / "example.mp4"
        clip_path.write_bytes(b"clip")

    monkeypatch.setattr(app_module, "create_clip", fake_create_clip)
    response = client.post(f"/api/videos/{video_id}/process")

    assert response.status_code == 200
    assert response.json()["moments"][0]["title"] == "Interesting moment 1"


def test_process_endpoint_returns_generated_moments(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upload = client.post(
        "/api/videos",
        files={"file": ("example.mp4", b"video-data", "video/mp4")},
    )
    video_id = upload.json()["video_id"]

    async def fake_process(video_id: str) -> dict[str, object]:
        return {
            "video_id": video_id,
            "moments": [
                {
                    "title": "A useful moment",
                    "reason": "It explains the main idea.",
                    "start": 1.0,
                    "end": 10.0,
                    "captions": ["This is the caption."],
                    "clip_url": f"/api/videos/{video_id}/clips/example.mp4",
                }
            ],
        }

    monkeypatch.setattr(app_module, "process_video", fake_process)
    response = client.post(f"/api/videos/{video_id}/process")

    assert response.status_code == 200
    assert response.json()["moments"][0]["title"] == "A useful moment"


def test_find_moments_uses_transcript_rules() -> None:
    moments = find_moments(
        [
            {"start": 2.0, "end": 5.0, "text": "A normal sentence"},
            {"start": 20.0, "end": 24.0, "text": "This is an important secret!"},
            {"start": 40.0, "end": 44.0, "text": "The amazing result"},
        ],
        duration=60,
    )

    assert len(moments) == 2
    assert all(5 <= moment["end"] - moment["start"] <= 45 for moment in moments)
    assert "important" in moments[0]["reason"]


def test_build_srt_uses_clip_relative_timestamps() -> None:
    srt = build_srt(
        [
            {"start": 8.0, "end": 10.0, "text": "Hello"},
            {"start": 10.0, "end": 12.0, "text": "world"},
        ],
        start=9.0,
        end=11.0,
    )

    assert "00:00:00,000 --> 00:00:01,000" in srt
    assert "00:00:01,000 --> 00:00:02,000" in srt
    assert "Hello" in srt
    assert "world" in srt
