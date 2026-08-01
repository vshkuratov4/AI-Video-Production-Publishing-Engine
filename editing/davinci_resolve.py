"""
DaVinci Resolve scripting integration.

Takes the 10 watermarked per-image clips for a story row, assembles them on a
timeline alongside background music and a fixed outro clip, and drives
Resolve's render queue to produce the final vertical-format video file.

This module talks to a *running* DaVinci Resolve Studio instance over its
Python scripting API (`DaVinciResolveScript`), not a headless library --
Resolve must already be open before `create_video_for_row` is called.
"""
import os
import sys
import time

from config import settings
from media_processing.watermark import convert_image_to_video
from utils.logging_setup import get_logger

log = get_logger(__name__)

IMAGES_PER_ROW = 10
TIMELINE_FRAME_RATE = "24"
TIMELINE_WIDTH = "720"
TIMELINE_HEIGHT = "1280"


def _load_resolve_scripting_module():
    """Import DaVinci Resolve's scripting module from its install location.

    Resolve does not ship its scripting module on `sys.path` by default, so
    the folder configured via `DAVINCI_SCRIPTING_MODULES_PATH` must be added
    at runtime before the import can succeed.

    Returns:
        The imported `DaVinciResolveScript` module.

    Raises:
        Exception: If the module can't be found (Resolve isn't installed, or
            the configured path is wrong for this OS/install).
    """
    sys.path.append(settings.DAVINCI_SCRIPTING_MODULES_PATH)
    try:
        import DaVinciResolveScript as dvr
        log.info("[DaVinci Resolve] Scripting module successfully loaded.")
        return dvr
    except ImportError:
        raise Exception(
            "[DaVinci Resolve] ERROR: Could not find DaVinciResolveScript. "
            "Is Resolve installed and running?"
        )


def create_video_for_row(row_number, folder_path):
    """Assemble and render the final video for one story/prompt row.

    Steps: watermark each of the row's 10 source images into a 3s clip,
    open a scripting connection to a running Resolve instance, build a new
    project + timeline, append the 10 clips + background music + outro clip
    in order, queue a render job, and block until rendering completes.

    Args:
        row_number: The 1-indexed Excel row this video corresponds to (used
            to name the Resolve project and the output file, e.g. "Video_12.mov").
        folder_path: Directory containing `Image_1.jpeg` .. `Image_10.jpeg`
            for this row; the temporary clips and final render are written
            here too.

    Returns:
        str: Absolute path to the final rendered `.mov` file.

    Raises:
        Exception: If any step fails -- watermarking, Resolve not running,
            project/timeline creation, media import/append, or the render
            job itself failing to start.
    """
    log.info(f"[Video Creation] Starting video creation for row {row_number}")
    temp_dir = os.path.join(folder_path, "temp")
    os.makedirs(temp_dir, exist_ok=True)

    # --- Step 1: convert each still image into a short watermarked clip --- #
    video_clips = []
    for i in range(1, IMAGES_PER_ROW + 1):
        image_path = os.path.join(folder_path, f"Image_{i}.jpeg")
        clip_out = os.path.join(temp_dir, f"Image_{i}_3s.mp4")
        log.info(f"[Video Creation] Converting Image_{i}.jpeg => {os.path.basename(clip_out)} ...")
        try:
            convert_image_to_video(image_path, clip_out)
            video_clips.append(clip_out)
        except Exception as e:
            raise Exception(f"[Video Creation] ERROR converting Image_{i}. Details:\n{e}")

    # --- Step 2: connect to the running Resolve instance --- #
    log.info("[DaVinci Resolve] Initializing scripting connection...")
    dvr = _load_resolve_scripting_module()

    resolve = dvr.scriptapp("Resolve")
    if not resolve:
        raise Exception("[DaVinci Resolve] ERROR: DaVinci Resolve is not running. Please start it before proceeding.")
    resolve.OpenPage("edit")

    # --- Step 3: create a fresh project scoped to this row --- #
    project_name = f"ContentProject_{int(time.time())}"
    project = resolve.GetProjectManager().CreateProject(project_name)
    if not project:
        raise Exception("[DaVinci Resolve] ERROR: Unable to create a new project.")
    log.info(f"[DaVinci Resolve] SUCCESS: Created new project '{project.GetName()}'.")

    # Vertical short-form format: 720x1280 @ 24fps (matches the watermarked clips).
    project.SetSetting("timelineFrameRate", TIMELINE_FRAME_RATE)
    project.SetSetting("timelinePlaybackFrameRate", TIMELINE_FRAME_RATE)
    project.SetSetting("timelineResolutionWidth", TIMELINE_WIDTH)
    project.SetSetting("timelineResolutionHeight", TIMELINE_HEIGHT)
    log.info("[DaVinci Resolve] Applied standard vertical short-form settings (720x1280 @ 24fps).")

    media_pool = project.GetMediaPool()
    timeline = media_pool.CreateEmptyTimeline("MainTimeline")
    if not timeline:
        raise Exception("[DaVinci Resolve] ERROR: Failed to create an empty timeline.")
    timeline.SetStartTimecode("00:00:00:00")
    log.info("[DaVinci Resolve] SUCCESS: Created 'MainTimeline' with a 00:00:00:00 start timecode.")

    # --- Step 4: append the 10 watermarked clips, in order --- #
    for idx, clip_path in enumerate(video_clips, start=1):
        imported_items = media_pool.ImportMedia([clip_path])
        if not imported_items:
            raise Exception(f"[DaVinci Resolve] ERROR: Failed to import clip: {clip_path}")
        if not media_pool.AppendToTimeline(imported_items):
            raise Exception(f"[DaVinci Resolve] ERROR: Failed to append clip: {clip_path} to timeline.")
        log.info(f"[DaVinci Resolve] Appended video clip 'Image_{idx}.mp4' to timeline.")

    # --- Step 5: append background music (runs under the whole sequence) --- #
    audio_file = os.path.join(settings.SHARED_ASSETS_DIR, settings.BACKGROUND_MUSIC_FILENAME)
    audio_items = media_pool.ImportMedia([audio_file])
    if not audio_items:
        raise Exception("[DaVinci Resolve] ERROR: Failed to import background audio.")
    if not media_pool.AppendToTimeline(audio_items):
        raise Exception("[DaVinci Resolve] ERROR: Failed to append background audio to timeline.")
    log.info("[DaVinci Resolve] SUCCESS: Background music added to timeline.")

    # --- Step 6: append the fixed outro clip (e.g. a subscribe call-to-action) --- #
    outro_video = os.path.join(settings.SHARED_ASSETS_DIR, settings.OUTRO_CLIP_FILENAME)
    outro_items = media_pool.ImportMedia([outro_video])
    if not outro_items:
        raise Exception("[DaVinci Resolve] ERROR: Failed to import the outro clip.")
    if not media_pool.AppendToTimeline(outro_items):
        raise Exception("[DaVinci Resolve] ERROR: Failed to append outro clip to timeline.")
    log.info("[DaVinci Resolve] SUCCESS: Outro clip appended to timeline.")

    # --- Step 7: configure and start the render --- #
    final_video_name = f"Video_{row_number}.mov"
    output_video_path = os.path.join(folder_path, final_video_name)
    render_settings = {
        "TargetDir": folder_path,
        "CustomName": f"Video_{row_number}",
        "Format": "mov",
        "Codec": "H264",
        "Resolution": "720x1280",
        "FrameRate": TIMELINE_FRAME_RATE,
        "Quality": "Medium",
        "AudioCodec": "AAC",
    }
    project.SetRenderSettings(render_settings)
    log.info("[DaVinci Resolve] Starting the final video render now...")
    job_id = project.AddRenderJob()
    if job_id and project.StartRendering():
        log.info("[DaVinci Resolve] SUCCESS: Render job queued and started.")
    else:
        raise Exception("[DaVinci Resolve] ERROR: Render job could not be started.")

    # Block until Resolve finishes writing the output file.
    while project.IsRenderingInProgress():
        log.info("[DaVinci Resolve] ... Render in progress, waiting 5 seconds ...")
        time.sleep(5)
    log.info("[DaVinci Resolve] SUCCESS: Rendering has finished.")

    # --- Step 8: clean up the intermediate watermarked clips --- #
    if os.path.exists(temp_dir):
        for f in os.listdir(temp_dir):
            os.remove(os.path.join(temp_dir, f))
        os.rmdir(temp_dir)
        log.info("[Cleanup] Deleted the temporary folder that held short MP4 clips.")

    log.info(f"[Video Creation] SUCCESS: Final video is located at:\n  {output_video_path}")
    return output_video_path
