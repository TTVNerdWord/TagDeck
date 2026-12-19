"""Build a tiny synthetic demo folder and a separate demo config.

Requirements: ffmpeg on PATH and Pillow (already a dev dependency for tests).
The audio files are silent placeholders; none of the tracker's music is included.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw
from tomlkit import parse

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "demo"
MUSIC = DEMO / "music"
COVERS = DEMO / "covers"


def make_audio(target: Path, seconds: float, args: list[str]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", str(seconds),
        *args, str(target),
    ]
    subprocess.run(command, check=True)


def make_cover(target: Path, colour: tuple[int, int, int], initials: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (360, 360), colour)
    draw = ImageDraw.Draw(image)
    for index in range(6):
        draw.ellipse((260 + index * 12, -90 + index * 22, 470 + index * 12, 120 + index * 22), outline=(255, 255, 255), width=2)
    draw.rounded_rectangle((24, 24, 335, 335), radius=24, outline=(255, 250, 238), width=4)
    draw.text((58, 122), initials, fill=(255, 250, 238))
    draw.text((60, 160), initials, fill=(255, 250, 238))
    image.save(target)


def main() -> None:
    MUSIC.mkdir(parents=True, exist_ok=True)
    make_audio(MUSIC / "Dream V1.mp3", 113.0, ["-c:a", "libmp3lame", "-b:a", "24k"])
    make_audio(MUSIC / "Ken Car$on - Dream_2.flac", 113.0, ["-c:a", "flac"])
    make_audio(MUSIC / "Rubberbandz Poppin (prod. TM88).ogg", 165.0, ["-c:a", "libvorbis", "-q:a", "1"])
    make_audio(MUSIC / "Playboi Carti - Im In This Bitch V1.m4a", 30.0, ["-c:a", "aac", "-b:a", "32k"])
    make_audio(MUSIC / "32.wav", 43.0, ["-c:a", "pcm_s16le"])
    make_audio(MUSIC / "unknown_recording_73.mp3", 73.0, ["-c:a", "libmp3lame", "-b:a", "24k"])
    make_audio(MUSIC / "Intro.mp3", 15.0, ["-c:a", "libmp3lame", "-b:a", "24k"])
    make_audio(MUSIC / "Totally Unknown.m4a", 5.0, ["-c:a", "aac", "-b:a", "32k"])

    make_cover(COVERS / "before-boy-barbie.jpg", (38, 68, 48), "BBB")
    make_cover(COVERS / "a-great-chaos.png", (142, 63, 46), "AGC")
    make_cover(COVERS / "teen-x.jpg", (32, 88, 93), "TX")

    source_config = (ROOT / "config.toml").read_text(encoding="utf-8")
    document = parse(source_config)
    covers = document["covers"]
    covers["Ken Carson — Before Boy Barbie"] = "covers/before-boy-barbie.jpg"
    covers["Ken Carson — A Great Chaos"] = "covers/a-great-chaos.png"
    covers["Ken Carson — Teen X"] = "covers/teen-x.jpg"
    (DEMO / "config.toml").write_text(document.as_string(), encoding="utf-8")
    print(f"Demo built in {DEMO}")
    print("Run: .venv\\Scripts\\python.exe run.py --config demo\\config.toml")
    print(f"Music folder: {MUSIC}")


if __name__ == "__main__":
    main()
