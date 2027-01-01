# Jones Texture Studio 3

THIS HAS BEEN MADE BY AI. 

Extract the whole folder and run `Jones Texture Studio 3.exe`. Keep
`_internal` and `vendor` beside the executable. The app runs locally and
includes the Real-ESRGAN Vulkan backend and model.

## Replace one texture

1. Open a MAT, PNG, GOB or CND. For a GOB, select a MAT or CND and then
   select the embedded material if needed.
2. Select **Replace with PNG** and choose your custom image. Its dimensions
   must be powers of two, up to 2048 per side.
3. Optionally choose **AI upscale**, then select **Save MAT**.
   The original material name is retained for game overrides.

PNG replacement supports single-frame materials. Animated MAT files can be
upscaled with their frames preserved.

## Batch processing

1. Open **Batch studio**.
2. Use **Add files** for multiple loose MAT/PNG files or **Browse GOB / CND**
   to select embedded materials. Use Ctrl or Shift to select multiple entries.
3. Choose an output folder. Existing files are skipped.
4. Optionally choose a custom PNG folder. Match PNG stems to material names,
   for example `cyn_sky_overhead.png` replaces `cyn_sky_overhead.mat`.
   Unmatched materials use their original images.
5. Set AI upscale, scale and maximum pixels, then select **Run batch**.
   A report is written to the output folder. Stop after current ends the
   batch after the current material finishes.

The progress bar tracks completed materials and GPU progress within the current
material. Each row shows its status. Double-click a row to see its error
details. **Retry failed** processes only failed rows, using the current
settings and output folder. Saved files are preserved and existing outputs are
skipped. Change the GPU tile size or fix a source before retrying if needed.

The single-texture view also shows AI progress. Its **Retry AI** button
restarts a failed upscale.

## Size and format

The maximum is 2048 pixels on the longest side. A 1024-pixel input at 4x
with a 2048 limit outputs 2048 pixels on its longest side. Inputs already at
the limit are copied without AI inference. Choose a larger limit if needed
when using the 1024 setting. The 2x mode uses the 4x model and resizes its result.

MAT v50 RGB/RGBA materials are supported. The app retains the source channel
layout and frame count, regenerates mipmaps, and resizes alpha separately.
Custom transparent PNGs promote RGB materials to 1-bit-alpha ARGB1555.
Indexed materials are unsupported. AI may change fine details or introduce
seams, especially on repeating textures. Inspect results in-game.

To test a saved MAT, copy it under its original name into
`%APPDATA%\Jones3DEX\GameData\mat\` and restart Jones3D EX with External
Materials enabled. Remove only your override to restore the original.

## Source and credits

Python source is included. To run from source, install Python 3.12 and
`pillow` and `numpy`, then run `python studio.py`.
The bundled AI backend is from the
[Real-ESRGAN Windows portable release](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0).
See `vendor/Real-ESRGAN-LICENSE.txt`. Material format references are from
[Jones3D EX](https://github.com/seelenkuchen/Jones3DEX).
