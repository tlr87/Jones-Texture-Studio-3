from pathlib import Path
import subprocess
import tempfile
import os
import sys
import re
from collections import deque
from PIL import Image
from mat_format import Material, RESAMPLE

ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
BACKEND = ROOT / "vendor" / "realesrgan-portable"


def upscale(mat, scale=4, tile=128, notify=lambda message: None, max_size=2048,
            progress=lambda fraction: None):
    if scale not in (2, 4):
        raise ValueError("Choose 2x or 4x.")
    if max_size not in (1024, 2048):
        raise ValueError("Choose a 1024 or 2048 pixel limit.")
    if any(max(im.size) > max_size for im in mat.frames):
        raise ValueError("Input exceeds the selected size limit. Resize it first.")
    result = []
    with tempfile.TemporaryDirectory(prefix="jones-texture-") as tmp:
        folder = Path(tmp)
        for i, im in enumerate(mat.frames):
            factor = min(scale, max_size // max(im.size))
            if factor <= 1:
                notify(f"Frame {i+1} is already at the size limit.")
                result.append(im.copy())
                progress((i+1) / len(mat.frames))
                continue
            notify(f"Upscaling frame {i+1} of {len(mat.frames)}…")
            source, dest = folder / "input.png", folder / "output.png"
            im.convert("RGB").save(source)
            if dest.exists():
                dest.unlink()
            cmd = [str(BACKEND / "realesrgan-ncnn-vulkan.exe"),
                   "-i", str(source), "-o", str(dest),
                   "-m", str(BACKEND / "models"), "-n", "realesrgan-x4plus",
                   "-s", "4", "-t", str(tile), "-j", "1:1:1", "-v"]
            tail = deque(maxlen=30)
            last_percent = -1
            with subprocess.Popen(cmd, cwd=BACKEND, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, errors="replace", bufsize=1,
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0) as proc:
                for line in proc.stdout:
                    tail.append(line.rstrip())
                    match = re.search(r"(\d+(?:\.\d+)?)%", line)
                    if match:
                        percent = min(100, int(float(match.group(1))))
                        if percent > last_percent:
                            last_percent = percent
                            progress((i + percent / 100) / len(mat.frames))
                code = proc.wait()
            if code or not dest.exists():
                raise RuntimeError("Real-ESRGAN failed. Check Vulkan/GPU drivers and try a smaller tile.\n"
                                   + "\n".join(tail)[-1800:])
            with Image.open(dest) as output:
                rgb = output.convert("RGB")
            target = (im.width * factor, im.height * factor)
            if rgb.size != target:
                rgb = rgb.resize(target, RESAMPLE)
            alpha = im.getchannel("A").resize(target, RESAMPLE)
            rgb.putalpha(alpha)
            result.append(rgb)
            progress((i+1) / len(mat.frames))
    return Material(mat.name, result, mat.color, mat.mips, mat.cel_metadata)
