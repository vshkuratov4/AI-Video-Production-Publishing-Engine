"""
Watermarking / image-to-clip post-processing.

Converts a single still image into a short, watermarked vertical video clip
using FFmpeg. Each generated story image becomes one of these clips before
being handed to DaVinci Resolve for final assembly.
"""
import os
import subprocess

from config import settings
from utils.logging_setup import get_logger

log = get_logger(__name__)


def convert_image_to_video(image_path, output_mp4, duration_sec=3, fps=24):
    """Turn a still image into a short, watermarked MP4 clip via FFmpeg.

    The FFmpeg filter graph does the following:
      1. `[0:v]scale=720:1280[bg]` -- scales the source image to fill the
         720x1280 vertical (Shorts) frame; this becomes the "bg" (background)
         stream.
      2. `[1:v]scale=W:-1,split=2[wm1][wm2]` -- scales the watermark to
         `WATERMARK_OVERLAY_WIDTH` px wide (height auto-computed to preserve
         aspect ratio via `-1`), then duplicates it into two identical
         streams so it can be overlaid in two different corners.
      3. `[bg][wm2]overlay=main_w-overlay_w-20:0[tmp]` -- overlays one
         watermark copy in the top-right corner, 20px in from the right edge
         and flush with the top; result is the intermediate "tmp" stream.
      4. `[tmp][wm1]overlay=main_w-overlay_w-20:main_h-overlay_h-20` --
         overlays the second copy in the bottom-right corner, 20px in from
         both the right and bottom edges.

    Args:
        image_path: Path to the source still image.
        output_mp4: Path the watermarked clip should be written to.
        duration_sec: Clip length in seconds (default 3).
        fps: Output frame rate (default 24, matching the Resolve timeline).

    Raises:
        Exception: If the underlying `ffmpeg` process exits with a non-zero
            status; the process's stderr is included in the message.
    """
    log.info(f"[FFmpeg] Converting {os.path.basename(image_path)} into a watermarked video clip...")
    ffmpeg_cmd = [
        settings.FFMPEG_EXE,
        "-y",  # overwrite output_mp4 if it already exists
        "-loop", "1", "-i", image_path,  # loop the still image to fill duration_sec
        "-i", settings.WATERMARK_PATH,
        "-filter_complex",
        (
            f"[0:v]scale=720:1280[bg];"
            f"[1:v]scale={settings.WATERMARK_OVERLAY_WIDTH}:-1,split=2[wm1][wm2];"
            f"[bg][wm2]overlay=main_w-overlay_w-20:0[tmp];"
            f"[tmp][wm1]overlay=main_w-overlay_w-20:main_h-overlay_h-20"
        ),
        "-t", str(duration_sec),
        "-r", str(fps),
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",  # widely-compatible pixel format for downstream editing/playback
        output_mp4,
    ]
    try:
        subprocess.run(ffmpeg_cmd, check=True, capture_output=True)
        log.info(f"[FFmpeg] SUCCESS: Created clip {os.path.basename(output_mp4)}")
    except subprocess.CalledProcessError as e:
        raise Exception(f"[FFmpeg] ERROR while creating video: {e.stderr.decode().strip()}")
