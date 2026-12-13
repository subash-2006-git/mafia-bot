"""Make the narrator's default clips on this computer, in assets/voice/.

    pip install piper-tts
    python tools/make_voice.py

The first run downloads the voice. Any clip can be replaced afterwards: record your
own with the same file name, or upload one on the dashboard's Voice page.
"""

import argparse
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bot.services.narrator import CLIP_DIR, LINES, default_clip  # noqa: E402

VOICES = Path(__file__).with_name(".voices")


def main() -> None:
    options = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    options.add_argument("--voice", default="en_US-ljspeech-high",
                         help="a Piper voice name (check its licence before sharing clips)")
    options.add_argument("--replace", action="store_true", help="remake clips that exist")
    args = options.parse_args()
    try:
        from piper_tts import PiperVoice
    except ImportError:
        sys.exit("First run:  pip install piper-tts")

    VOICES.mkdir(exist_ok=True)
    model = VOICES / f"{args.voice}.onnx"
    if not model.is_file():
        subprocess.run([sys.executable, "-m", "piper_tts.download_voices", args.voice,
                        "--download-dir", str(VOICES)], check=True)
    voice = PiperVoice.load(model)
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    for moment, (_, words) in LINES.items():
        existing = default_clip(moment)
        if existing is not None and not args.replace:
            print("kept ", existing.name)
            continue
        if existing is not None:
            existing.unlink()
        with wave.open(str(CLIP_DIR / f"{moment}.wav"), "wb") as out:
            voice.synthesize_wav(words, out)
        print("made ", f"{moment}.wav")


if __name__ == "__main__":
    main()
