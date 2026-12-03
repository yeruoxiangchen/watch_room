"""Generate the original calibration clip. Each frame displays its own timeline."""
import math
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

out = Path(sys.argv[1])
width, height, fps = 640, 360, 20
sky = Image.new("RGB", (width, height))
draw = ImageDraw.Draw(sky)
for y in range(height):
    t = y / height
    draw.line((0, y, width, y), fill=(int(23 + 191*t), int(38 + 94*t), int(61 + 48*t)))
rng = random.Random(41)
for _ in range(110):
    x, y = rng.randrange(width), rng.randrange(160)
    draw.point((x, y), fill=(142, 153, 157))
try:
    font = ImageFont.truetype("DejaVuSansMono.ttf", 12)
except OSError:
    font = ImageFont.load_default()
ffmpeg = os.environ.get("FFMPEG") or shutil.which("ffmpeg") or "/data/zjr/video_clip_studio/tools/ffmpeg/ffmpeg"
tmp = out / "demo.part.webm"
cmd = [ffmpeg, "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
       "-s", f"{width}x{height}", "-r", str(fps), "-i", "-", "-an", "-c:v", "libvpx",
       "-deadline", "realtime", "-cpu-used", "7", "-threads", "2", "-b:v", "550k",
       "-pix_fmt", "yuv420p", "-g", str(fps), str(tmp)]
with subprocess.Popen(cmd, stdin=subprocess.PIPE) as enc:
    for frame in range(fps * 45):
        sec = frame / fps
        im = sky.copy()
        d = ImageDraw.Draw(im)
        x, y = 444 + int(34 * math.sin(sec / 25)), 122 + int(sec * .65)
        d.ellipse((x-42, y-42, x+42, y+42), fill="#f8c889")
        for layer, (h, color) in enumerate([(210, "#846a76"), (247, "#535463"), (281, "#303e49"), (329, "#1c3038")]):
            points = [(i, h + 18*math.sin(i*.012 + 2*layer + sec*.014 * (layer+1))
                          + 9*math.cos(i*.023 - layer)) for i in range(0,width+3,3)]
            d.polygon([(0,height), *points, (width,height)], fill=color)
        if frame == 0:
            im.save(out / "poster.jpg", quality=92)
        d.text((16, height-26), f"00:{int(sec):02}.{(frame%fps)*1000//fps:03}", font=font, fill="#f8e4c5")
        enc.stdin.write(im.tobytes())
    enc.stdin.close()
    if enc.wait():
        raise RuntimeError("ffmpeg failed to encode the demo")
tmp.replace(out / "demo.webm")
