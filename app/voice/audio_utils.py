"""Audio preprocessing helpers for normalizing uploads into 16kHz mono WAV."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import wave
from pathlib import Path


def ensure_wav_16k_mono(input_path: Path) -> tuple[Path, bool]:
    """Return a path to a 16kHz mono 16-bit PCM WAV file and whether it's a temp file.

    Uses Python's built-in ``wave`` inspection when already valid, otherwise falls back
    to ``ffmpeg`` if installed on the host.
    """
    if input_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(input_path), "rb") as wf:
                if (wf.getnchannels() == 1 and wf.getframerate() == 16000
                        and wf.getsampwidth() == 2 and wf.getnframes() > 0
                        and len(wf.readframes(1)) == 2):
                    return input_path, False
        except (wave.Error, EOFError):
            pass

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None:
        raise ValueError(
            "Audio file is not 16kHz mono WAV and ffmpeg is not available to convert it."
        )

    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    tmp.close()
    out_path = Path(tmp.name)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(input_path),
        "-ac",
        "1",
        "-ar",
        "16000",
        "-sample_fmt",
        "s16",
        str(out_path),
    ]
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError as exc:
        out_path.unlink(missing_ok=True)
        raise ValueError('Cannot decode the uploaded audio file.') from exc
    return out_path, True
