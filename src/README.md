# AI Video Clipper

A tiny FastAPI application that uploads a video, uses local faster-whisper
speech recognition to find interesting moments, and creates captioned video clips.

## What happens when you use it?

1. **Upload:** Your browser sends a video to `/api/videos`.
2. **Extract audio:** FFmpeg separates the audio from the video.
3. **Transcribe:** A local faster-whisper model turns the audio into text with
   timestamps. The first run downloads the model; it then runs on your machine.
4. **Find moments:** Simple transcript rules score words and punctuation to
   choose up to three useful moments. No paid AI API is involved.
5. **Create captions:** The app turns the matching transcript segments into an
   SRT caption file.
6. **Create clips:** FFmpeg trims the original video and burns those captions
   into each clip.

The app keeps uploaded files and generated clips on the local disk. It uses
in-memory job records, so restarting the server clears the current job list.

## Install

From the repository root:

```bash
pip install -r requirements.txt
```

Install FFmpeg separately and make sure `ffmpeg` and `ffprobe` are on your PATH.
On Ubuntu:

```bash
sudo apt-get update
sudo apt-get install ffmpeg
```

## Run

```bash
uvicorn src.app:app --reload
```

Open <http://127.0.0.1:8000> and upload a video.

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/api/videos` | Upload a video |
| POST | `/api/videos/{id}/process` | Transcribe, find moments, and create clips |
| GET | `/api/videos/{id}/clips/{clip_id}.mp4` | Download or play a generated clip |

## Tests

```bash
pytest
```

The tests check upload validation, local processing without an API key, moment
rules, and caption timestamp formatting without needing FFmpeg or a paid account.
