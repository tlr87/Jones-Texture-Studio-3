"""Lazy texture references and safe batch processing."""
from dataclasses import dataclass
from pathlib import Path
from functools import lru_cache
from PIL import Image
from mat_format import (Material, RGB565, ARGB1555, read_mat, write_mat, gob_entries,
                        read_entry, cnd_materials, read_cnd_material)
from upscale import upscale


@lru_cache(maxsize=1)
def cached_cnd(path, entry):
    data = read_entry(path, entry) if entry else path.read_bytes()
    return data, cnd_materials(data)


@dataclass(frozen=True)
class Asset:
    path: Path
    entry: tuple | None = None
    material: str | None = None

    @property
    def name(self):
        if self.material:
            return self.material
        if self.entry:
            return self.entry[0].replace("\\", "/").split("/")[-1]
        return self.path.stem + ".mat"

    def load(self):
        if self.material:
            data, records = cached_cnd(self.path, self.entry)
            return read_cnd_material(data, self.material, records[self.material])
        if self.entry:
            data = read_entry(self.path, self.entry)
        else:
            data = self.path.read_bytes()
        suffix = self.entry[0].lower().split(".")[-1] if self.entry else self.path.suffix.lower()[1:]
        if suffix == "mat":
            return read_mat(data, self.name)
        if suffix == "png":
            with Image.open(self.path) as im:
                frame = im.convert("RGBA")
            validate_size(frame.size)
            color = ARGB1555 if frame.getchannel("A").getextrema()[0] < 255 else RGB565
            return Material(self.name, [frame], color)
        raise ValueError("Choose a MAT, PNG, or a material inside a CND.")


def validate_size(size):
    if any(v < 1 or v > 2048 or v & (v-1) for v in size):
        raise ValueError("Texture dimensions must be powers of two, up to 2048 per side.")


def replace_image(mat, path):
    if len(mat.frames) != 1:
        raise ValueError("Custom PNG replacement currently supports single-frame materials only.")
    with Image.open(path) as im:
        frame = im.convert("RGBA")
    validate_size(frame.size)
    color = mat.color
    if frame.getchannel("A").getextrema()[0] < 255 and not color[11]:
        color = ARGB1555
    return Material(mat.name, [frame], color, mat.mips, mat.cel_metadata)


def run_batch(assets, folder, scale, tile, limit, use_ai, custom_folder, notify, stop=None,
              progress=lambda done, total, name, status: None,
              detail=lambda done, total, name: None):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    replacements = {}
    if custom_folder:
        for p in Path(custom_folder).glob("*"):
            if p.is_file() and p.suffix.lower() == ".png":
                key = p.stem.lower()
                if key in replacements:
                    raise ValueError(f"Duplicate replacement name: {p.name}")
                replacements[key] = p
    results = []
    for i, asset in enumerate(assets):
        if stop and stop.is_set():
            break
        notify(f"{i+1}/{len(assets)} · {asset.name}")
        try:
            dest = folder / asset.name
            if dest.exists():
                raise FileExistsError("Output already exists; skipped.")
            mat = asset.load()
            custom = replacements.get(Path(asset.name).stem.lower())
            if custom:
                mat = replace_image(mat, custom)
            for frame in mat.frames:
                validate_size(frame.size)
            if any(max(frame.size) > limit for frame in mat.frames):
                raise ValueError(f"Input exceeds the {limit}px limit.")
            if use_ai:
                mat = upscale(mat, scale, tile, notify, max_size=limit,
                              progress=lambda fraction: detail(i + fraction, len(assets), asset.name))
            data = write_mat(mat)
            # Exclusive creation protects all pre-existing files.
            f = dest.open("xb")
            try:
                with f:
                    f.write(data)
            except Exception:
                dest.unlink(missing_ok=True)
                raise
            results.append((asset.name, "OK"))
        except FileExistsError:
            results.append((asset.name, "SKIPPED: output already exists."))
        except Exception as exc:
            results.append((asset.name, f"FAILED: {exc}"))
        progress(i+1, len(assets), asset.name, results[-1][1])
    return results
