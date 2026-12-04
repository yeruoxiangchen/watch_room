"""Build a minute of original timecode segments for the rolling live demo."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

media = Path(sys.argv[1])
destination = media / "live-clock"
if (destination / "59.ts").is_file():
    sys.exit(0)
ffmpeg = os.getenv("FFMPEG") or shutil.which("ffmpeg") or "/data/zjr/video_clip_studio/tools/ffmpeg/ffmpeg"
font = ImageFont.truetype("DejaVuSansMono.ttf", 64)
label = ImageFont.truetype("DejaVuSansMono.ttf", 18)
fps = 20
with tempfile.TemporaryDirectory(dir=media.parent / "tmp") as tmp:
    parts = Path(tmp) / "parts"
    parts.mkdir()
    args = [ffmpeg, "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "480x200",
            "-r", str(fps), "-i", "-", "-an", "-c:v", "libx264", "-preset", "ultrafast",
            "-threads", "2", "-pix_fmt", "yuv420p", "-g", str(fps), "-sc_threshold", "0",
            "-f", "segment", "-segment_time", "1", str(parts / "%02d.ts")]
    with subprocess.Popen(args, stdin=subprocess.PIPE) as encoder:
        for frame in range(fps * 60):
            image = Image.new("RGB", (480, 200), "#142438")
            draw = ImageDraw.Draw(image)
            draw.text((24, 16), "WATCH ROOM  /  SECONDS . MILLISECONDS", font=label, fill="#c5dfde")
            draw.text((24, 56), f"{frame//fps:02d}.{frame%fps*1000//fps:03d}", font=font, fill="white")
            draw.rectangle((24, 160, 24 + frame*432//(60*fps), 170), fill="#73d2be")
            encoder.stdin.write(image.tobytes())
        encoder.stdin.close()
        if encoder.wait() or len(list(parts.glob("*.ts"))) != 60:
            raise RuntimeError("Incomplete timecode segments")
    parts.rename(destination)
