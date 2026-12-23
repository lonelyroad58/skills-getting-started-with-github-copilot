"""A small FastAPI application for creating AI-powered video clips."""

import os
from pathlib import Path
from uuid import uuid4

from faster_whisper import WhisperModel
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from src.video_processing import (
    ProcessingError,
    build_srt,
    create_clip,
    extract_audio,
    find_moments,
    probe_duration,
)

app = FastAPI(
    title="AI Video Clipper",
    description="Upload a video, find interesting moments, and generate captioned clips.",
)

CURRENT_DIR = Path(__file__).parent
UPLOAD_DIR = Path(os.getenv("VIDEO_UPLOAD_DIR", CURRENT_DIR / "uploads")).resolve()
CLIP_DIR = Path(os.getenv("VIDEO_CLIP_DIR", CURRENT_DIR / "clips")).resolve()
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
CLIP_DIR.mkdir(parents=True, exist_ok=True)

MAX_UPLOAD_BYTES = 500 * 1024 * 1024
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm", ".m4v"}
VIDEOS: dict[str, dict[str, object]] = {}

app.mount("/static", StaticFiles(directory=CURRENT_DIR / "static"), name="static")

WHISPER_MODEL: WhisperModel | None = None


def _get_whisper_model() -> WhisperModel:
    global WHISPER_MODEL
    if WHISPER_MODEL is None:
        model_name = os.getenv("FASTER_WHISPER_MODEL", "base")
        device = os.getenv("FASTER_WHISPER_DEVICE", "cpu")
        compute_type = os.getenv("FASTER_WHISPER_COMPUTE_TYPE", "int8")
        WHISPER_MODEL = WhisperModel(
            model_name,
            device=device,
            compute_type=compute_type,
        )
    return WHISPER_MODEL


def _transcribe_audio(audio_path: Path) -> dict[str, object]:
    try:
        model = _get_whisper_model()
        segments, _ = model.transcribe(
            str(audio_path),
            vad_filter=True,
        )
        transcript_segments = [
            {
                "start": float(segment.start),
                "end": float(segment.end),
                "text": segment.text,
            }
            for segment in segments
        ]
    except (OSError, RuntimeError, ValueError) as exc:
        raise ProcessingError(
            f"Local faster-whisper transcription failed: {exc}"
        ) from exc

    if not transcript_segments:
        raise ProcessingError(
            "The local transcription did not contain any timestamped speech."
        )
    return {"segments": transcript_segments}


async def process_video(video_id: str) -> dict[str, object]:
    video = VIDEOS.get(video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Video not found")

    video_path = Path(str(video["path"]))
    audio_path = UPLOAD_DIR / f"{video_id}.wav"
    video["status"] = "processing"

    try:
        await run_in_threadpool(extract_audio, video_path, audio_path)
        transcript = await run_in_threadpool(_transcribe_audio, audio_path)
        duration = await run_in_threadpool(probe_duration, video_path)
        moments = await run_in_threadpool(
            find_moments,
            transcript["segments"],
            duration,
        )

        processed_moments = []
        for moment in moments:
            clip_id = uuid4().hex
            caption_path = CLIP_DIR / f"{clip_id}.srt"
            clip_path = CLIP_DIR / f"{clip_id}.mp4"
            start = float(moment["start"])
            end = float(moment["end"])
            caption_text = build_srt(transcript["segments"], start, end)
            caption_path.write_text(caption_text, encoding="utf-8")
            await run_in_threadpool(
                create_clip,
                video_path,
                clip_path,
                caption_path,
                start,
                end,
            )
            processed_moments.append(
                {
                    "title": moment["title"],
                    "reason": moment["reason"],
                    "start": start,
                    "end": end,
                    "captions": [
                        segment["text"].strip()
                        for segment in transcript["segments"]
                        if isinstance(segment, dict)
                        and float(segment["start"]) >= start
                        and float(segment["end"]) <= end
                    ],
                    "clip_url": f"/api/videos/{video_id}/clips/{clip_id}.mp4",
                }
            )

        video["status"] = "complete"
        return {"video_id": video_id, "moments": processed_moments}
    except ProcessingError as exc:
        video["status"] = "failed"
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/")
def root() -> RedirectResponse:
    return RedirectResponse(url="/static/index.html")


@app.post("/api/videos")
async def upload_video(file: UploadFile = File(...)) -> dict[str, object]:
    filename = file.filename or ""
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Choose an MP4, MOV, WEBM, or M4V video.",
        )

    video_id = uuid4().hex
    video_path = UPLOAD_DIR / f"{video_id}{extension}"
    size = 0

    try:
        with video_path.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    output.close()
                    video_path.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=413,
                        detail="Videos must be 500 MB or smaller.",
                    )
                output.write(chunk)
    except OSError as exc:
        video_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="Could not save the uploaded video.") from exc
    finally:
        await file.close()

    VIDEOS[video_id] = {
        "filename": filename,
        "path": str(video_path),
        "status": "uploaded",
    }
    return {
        "video_id": video_id,
        "filename": filename,
        "status": "uploaded",
    }


@app.post("/api/videos/{video_id}/process")
async def process_video_endpoint(video_id: str) -> dict[str, object]:
    return await process_video(video_id)


@app.get("/api/videos/{video_id}/clips/{clip_id}.mp4")
def get_clip(video_id: str, clip_id: str) -> FileResponse:
    if video_id not in VIDEOS:
        raise HTTPException(status_code=404, detail="Video not found")

    clip_path = CLIP_DIR / f"{clip_id}.mp4"
    if not clip_path.is_file():
        raise HTTPException(status_code=404, detail="Clip not found")
    return FileResponse(clip_path, media_type="video/mp4")
