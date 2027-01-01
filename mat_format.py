"""Jones3D MAT v50 and embedded CND material reader/writer."""
from dataclasses import dataclass
from pathlib import Path
import re
import struct
import numpy as np
from PIL import Image

RGB565 = (1, 16, 5, 6, 5, 11, 5, 0, 3, 2, 3, 0, 0, 0)
ARGB1555 = (2, 16, 5, 5, 5, 10, 5, 0, 3, 3, 3, 1, 15, 7)
RESAMPLE = Image.Resampling.LANCZOS


@dataclass
class Material:
    name: str
    frames: list
    color: tuple
    mips: int = 4
    cel_metadata: list | None = None


def validate_color(c):
    if len(c) != 14 or c[0] not in (1, 2) or c[1] not in (16, 24, 32):
        raise ValueError("Only 16/24/32-bit RGB or RGBA materials are supported.")
    used = 0
    for bits, shift in [(c[2], c[5]), (c[3], c[6]), (c[4], c[7]), (c[11], c[12])]:
        if bits < 0 or bits > 8 or shift < 0 or bits + shift > c[1]:
            raise ValueError("Unsupported color channel layout.")
        mask = ((1 << bits) - 1) << shift
        if used & mask:
            raise ValueError("Overlapping color channels.")
        used |= mask
    if not all(c[2:5]):
        raise ValueError("Missing RGB channels.")


def decode_pixels(raw, w, h, color):
    validate_color(color)
    bpp = color[1] // 8
    if len(raw) != w * h * bpp:
        raise ValueError("Truncated pixel data.")
    a = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, bpp).astype(np.uint32)
    v = np.zeros((h, w), dtype=np.uint32)
    for i in range(bpp):
        v |= a[:, :, i] << (8 * i)
    channels = []
    for bits, shift in [(color[2], color[5]), (color[3], color[6]),
                        (color[4], color[7]), (color[11], color[12])]:
        if bits:
            mask = (1 << bits) - 1
            channels.append((((v >> shift) & mask) * 255 // mask).astype(np.uint8))
        else:
            channels.append(np.full((h, w), 255, dtype=np.uint8))
    return Image.fromarray(np.stack(channels, axis=-1), "RGBA")


def encode_pixels(image, color):
    validate_color(color)
    a = np.asarray(image.convert("RGBA"), dtype=np.uint32)
    v = np.zeros(a.shape[:2], dtype=np.uint32)
    for i, (bits, shift) in enumerate([(color[2], color[5]), (color[3], color[6]),
                                       (color[4], color[7]), (color[11], color[12])]):
        if bits:
            q = (a[:, :, i] * ((1 << bits) - 1) + 127) // 255
            v |= q << shift
    return np.stack([(v >> (8*i)) & 255 for i in range(color[1] // 8)], axis=-1).astype(np.uint8).tobytes()


def read_mat(data, name):
    if len(data) < 76:
        raise ValueError("Truncated MAT header.")
    magic, version, kind, count, textures, *color = struct.unpack_from("<4s4I14i", data)
    if magic != b"MAT " or version != 50 or count != textures or not 1 <= count <= 256:
        raise ValueError("Expected a MAT v50 texture with matching cel and texture counts.")
    validate_color(color)
    p = 76
    metadata = []
    for _ in range(count):
        if p + 24 > len(data):
            raise ValueError("Truncated cel metadata.")
        flags = struct.unpack_from("<I", data, p)[0]
        size = 40 if flags & 8 else 24
        metadata.append(data[p:p+size])
        p += size
    frames = []
    mip_counts = []
    for _ in range(count):
        if p + 24 > len(data):
            raise ValueError("Truncated texture header.")
        w, h, _, _, _, mips = struct.unpack_from("<6I", data, p)
        p += 24
        if not (0 < w <= 8192 and 0 < h <= 8192 and 1 <= mips <= 14):
            raise ValueError("Invalid texture dimensions or mip count.")
        for level in range(mips):
            mw, mh = w >> level, h >> level
            if not mw or not mh:
                raise ValueError("Invalid mip chain.")
            size = mw * mh * (color[1] // 8)
            if p + size > len(data):
                raise ValueError("Truncated MAT pixels.")
            if level == 0:
                frames.append(decode_pixels(data[p:p+size], w, h, color))
            p += size
        mip_counts.append(mips)
    return Material(name, frames, tuple(color), min(mip_counts), metadata)


def write_mat(mat):
    validate_color(mat.color)
    if not mat.frames or len(mat.frames) > 256:
        raise ValueError("Invalid frame count.")
    n = len(mat.frames)
    out = bytearray(struct.pack("<4s4I14i", b"MAT ", 50, 2, n, n, *mat.color))
    if mat.cel_metadata and len(mat.cel_metadata) == n:
        out.extend(b"".join(mat.cel_metadata))
    else:
        for i in range(n):
            out.extend(struct.pack("<5if4i", 8, 0, 0, 0, 0, 1.0, 0, 0, 0, i))
    for im in mat.frames:
        w, h = im.size
        if not (0 < w <= 8192 and 0 < h <= 8192 and w & (w-1) == 0 and h & (h-1) == 0):
            raise ValueError("MAT dimensions must be powers of two, at most 8192.")
        levels = min(max(1, mat.mips), min(w, h).bit_length())
        out.extend(struct.pack("<6I", w, h, int(mat.color[11] > 0), 0, 0, levels))
        for level in range(levels):
            mip = im if level == 0 else im.resize((w >> level, h >> level), RESAMPLE)
            out.extend(encode_pixels(mip, mat.color))
    return bytes(out)


def gob_entries(path):
    with Path(path).open("rb") as f:
        head = f.read(12)
        if len(head) != 12:
            raise ValueError("Invalid GOB header.")
        magic, version, offset = struct.unpack("<4sII", head)
        if magic != b"GOB " or version != 20:
            raise ValueError("Expected GOB v20.")
        f.seek(offset)
        count, = struct.unpack("<I", f.read(4))
        if count > 100000:
            raise ValueError("Invalid GOB directory.")
        entries = []
        for _ in range(count):
            pos, size, name = struct.unpack("<II128s", f.read(136))
            name = name.split(b"\0")[0].decode("ascii", errors="replace")
            if name.lower().endswith((".mat", ".cnd")):
                entries.append((name, pos, size))
        return entries


def read_entry(path, entry):
    _, pos, size = entry
    with Path(path).open("rb") as f:
        f.seek(pos)
        data = f.read(size)
    if len(data) != size:
        raise ValueError("Truncated archive entry.")
    return data


def cnd_materials(data):
    """Locate and validate the contiguous embedded material table and pixel buffer."""
    def info(p):
        if p < 0 or p + 136 > len(data):
            return None
        raw = data[p:p+64].split(b"\0")[0]
        if not raw.lower().endswith(b".mat") or not all(32 <= ch < 127 for ch in raw):
            return None
        w, h, c, m = struct.unpack_from("<4I", data, p+64)
        color = struct.unpack_from("<14i", data, p+80)
        if not (0 < w <= 4096 and 0 < h <= 4096 and 0 < c <= 256 and 0 < m <= min(w,h).bit_length()):
            return None
        try:
            validate_color(color)
        except ValueError:
            return None
        size = sum((w >> i) * (h >> i) * (color[1] // 8) for i in range(m)) * c
        return raw.decode("ascii"), w, h, c, m, color, size

    for match in re.finditer(rb"[ -~]{1,60}\.mat\x00", data, re.I):
        # Names are fixed 64-byte fields. Find their exact start by walking back
        # through printable characters, then validate the whole table.
        p = match.start()
        if not info(p):
            continue
        start = p
        while info(start-136):
            start -= 136
        end = start
        records = []
        while (record := info(end)) is not None:
            records.append(record)
            end += 136
        if start < 4 or not records:
            continue
        total, = struct.unpack_from("<I", data, start-4)
        if total != sum(r[-1] for r in records) or end + total > len(data):
            continue
        result = {}
        pos = end
        for name, w, h, c, m, color, size in records:
            result[name] = (pos, w, h, c, m, color, size)
            pos += size
        return result
    raise ValueError("No supported embedded CND material table found.")


def read_cnd_material(data, name, record):
    pos, w, h, c, m, color, size = record
    frame_size = sum((w >> i)*(h >> i)*(color[1]//8) for i in range(m))
    frames = []
    for i in range(c):
        p = pos + i * frame_size
        frames.append(decode_pixels(data[p:p+w*h*(color[1]//8)], w, h, color))
    return Material(name, frames, color, m)
