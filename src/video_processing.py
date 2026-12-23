"""Helpers for inspecting videos and creating captioned clips."""

import re
import subprocess
from pathlib import Path
from typing import Any


class ProcessingError(RuntimeError):
    """A user-readable error caused by a video-processing step."""


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        tool = command[0]
        raise ProcessingError(
            f"{tool} is not installed. Install FFmpeg and make sure it is on PATH."
        ) from exc

    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip()
        raise ProcessingError(f"{command[0]} failed: {message}")
    return result


def extract_audio(video_path: Path, audio_path: Path) -> None:
    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "wav",
            str(audio_path),
        ]
    )


def probe_duration(video_path: Path) -> float:
    result = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ]
    )
    try:
        return float(result.stdout.strip())
    except ValueError as exc:
        raise ProcessingError("ffprobe could not determine the video duration.") from exc


def create_clip(
    video_path: Path,
    clip_path: Path,
    caption_path: Path,
    start: float,
    end: float,
) -> None:
    duration = max(0.1, end - start)
    subtitle_filter = (
        f"subtitles={caption_path}:"
        "force_style='FontName=Arial,FontSize=24,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "BorderStyle=1,Outline=2,Shadow=0'"
    )
    _run(
        [
            "ffmpeg",
            "-y",
            "-ss",
            f"{start:.3f}",
            "-i",
            str(video_path),
            "-t",
            f"{duration:.3f}",
            "-vf",
            subtitle_filter,
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(clip_path),
        ]
    )


def _format_srt_timestamp(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1_000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def build_srt(
    segments: list[dict[str, Any]],
    start: float,
    end: float,
) -> str:
    captions = []
    for segment in segments:
        segment_start = float(segment["start"])
        segment_end = float(segment["end"])
        if segment_end <= start or segment_start >= end:
            continue
        captions.append(
            (
                _format_srt_timestamp(max(segment_start, start) - start),
                _format_srt_timestamp(min(segment_end, end) - start),
                str(segment["text"]).strip(),
            )
        )

    return "\n\n".join(
        f"{index}\n{caption_start} --> {caption_end}\n{text}"
        for index, (caption_start, caption_end, text) in enumerate(captions, 1)
    ) + ("\n" if captions else "")


INTERESTING_WORDS = {
    "amazing",
    "awesome",
    "because",
    "best",
    "finally",
    "important",
    "key",
    "mistake",
    "now",
    "secret",
    "surprise",
    "tip",
    "today",
    "wow",
}


def find_moments(
    segments: list[dict[str, Any]],
    duration: float,
) -> list[dict[str, object]]:
    """Choose up to three useful transcript windows using simple text rules."""
    if duration < 5:
        raise ProcessingError("The video is too short to create a 5-second clip.")

    candidates = []
    for segment in segments:
        try:
            start = max(0.0, float(segment["start"]))
            end = min(duration, float(segment["end"]))
            text = str(segment["text"]).strip()
        except (KeyError, TypeError, ValueError):
            continue
        if end <= start or not text:
            continue

        words = re.findall(r"[a-zA-Z']+", text.lower())
        interesting = sorted(set(words) & INTERESTING_WORDS)
        score = len(words) * 0.1 + len(interesting) * 3
        if "?" in text:
            score += 2
        if "!" in text:
            score += 2
        candidates.append(
            {
                "start": start,
                "end": end,
                "score": score,
                "interesting": interesting,
                "text": text,
            }
        )

    if not candidates:
        raise ProcessingError("The transcript did not contain any usable speech.")

    target_duration = min(15.0, duration)
    selected = []
    for candidate in sorted(candidates, key=lambda item: float(item["score"]), reverse=True):
        start = max(0.0, float(candidate["start"]) - target_duration / 2)
        end = min(duration, start + target_duration)
        start = max(0.0, end - target_duration)

        if any(
            start < float(moment["end"]) and end > float(moment["start"])
            for moment in selected
        ):
            continue

        interesting = candidate["interesting"]
        reason = (
            f"The transcript uses engaging words such as {', '.join(interesting[:3])}."
            if interesting
            else "This section contains a substantial spoken idea."
        )
        selected.append(
            {
                "start": start,
                "end": end,
                "title": f"Interesting moment {len(selected) + 1}",
                "reason": reason,
            }
        )
        if len(selected) == 3:
            break

    selected.sort(key=lambda item: float(item["start"]))
    return selected
