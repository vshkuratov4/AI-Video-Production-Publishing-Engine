"""
Entry point for the automated short-form content video pipeline.

Pipeline for one sheet row: read the next unprocessed row from the story
sheet -> generate any missing images via Automatic1111 -> assemble/watermark
/render the video in DaVinci Resolve -> upload to YouTube (regular +
made-for-kids) -> notify via Gmail -> mark the row DONE in the sheet.

Run directly (`python main.py`): with `TEST_MODE=True` (see `.env`),
processes the next row immediately; with `TEST_MODE=False`, runs
continuously on the scheduler defined in `utils.scheduler`.
"""
import os
import sys

from config import settings
from data.sheet_parser import find_next_unprocessed_row, get_row_folder, iter_prompts, mark_row_done
from editing.davinci_resolve import create_video_for_row
from generators.automatic1111 import generate_image
from uploader.gmail_notifier import send_crash_notification, send_email_notification
from uploader.youtube import upload_video_to_youtube
from utils.logging_setup import get_logger
from utils.scheduler import run_scheduler

log = get_logger(__name__)

IMAGES_PER_ROW = 10


def process_next_row():
    """Run the full pipeline for the next unprocessed sheet row, if any.

    This is the single orchestration point that calls into every module:
    `data.sheet_parser` (find/mark rows), `generators.automatic1111`
    (images), `editing.davinci_resolve` (render), `uploader.youtube`
    (publish), and `uploader.gmail_notifier` (notify). No-op if every row is
    already marked DONE.

    Raises:
        Exception: Propagates any failure from image generation, video
            rendering, or YouTube upload -- the caller (`__main__` below, or
            `utils.scheduler.run_scheduler`) is responsible for catching
            this, sending a crash notification, and exiting.
    """
    result = find_next_unprocessed_row()
    if result is None:
        return
    row_data, next_row, wb, sheet = result

    folder_path = get_row_folder(next_row)

    # Skip regeneration entirely if a previous run already produced all 10
    # images for this row (e.g. the pipeline crashed after imaging but
    # before rendering, and is now being re-run).
    all_images_present = all(
        os.path.exists(os.path.join(folder_path, f"Image_{i}.jpeg"))
        for i in range(1, IMAGES_PER_ROW + 1)
    )

    if not all_images_present:
        log.info("[Process Row] Not all 10 images exist; generating any missing images now...")
        for col_index, prompt in iter_prompts(row_data):
            image_filename = f"Image_{col_index + 1}.jpeg"
            output_path = os.path.join(folder_path, image_filename)
            log.info(f"[Process Row] => Generating image file '{image_filename}'\n   Prompt: {prompt}")
            try:
                success = generate_image(prompt, settings.CHOSEN_SAMPLER, settings.CHOSEN_SCHEDULER, output_path)
                if success:
                    log.info(f"[Process Row] SUCCESS: Image {col_index + 1} generated.")
            except Exception as e:
                raise Exception(
                    f"[Process Row] ERROR: Image generation failed for row={next_row}, col={col_index + 1}.\n{e}"
                )

    log.info(f"[Process Row] CONFIRMATION: All 10 images for row {next_row} now exist.")
    log.info("[Process Row] Proceeding to create the final video...")

    video_path = create_video_for_row(next_row, folder_path)
    if not video_path:
        raise Exception(f"[Process Row] ERROR: Video creation failed for row {next_row}.")

    log.info("[Process Row] SUCCESS: Video creation completed.")
    log.info("[Process Row] Proceeding to upload the video to YouTube...")

    # Two separate uploads (regular Short + a made-for-kids-flagged copy) are
    # both required by the original workflow this pipeline automates.
    yt_response = upload_video_to_youtube(video_path, made_for_kids=False)
    if not yt_response:
        raise Exception(f"[Process Row] ERROR: YouTube upload failed for row {next_row} (regular short).")

    yt_response_kids = upload_video_to_youtube(video_path, made_for_kids=True)
    if not yt_response_kids:
        raise Exception(f"[Process Row] ERROR: YouTube upload failed for row {next_row} (kids short).")

    log.info("[Process Row] SUCCESS: Both YouTube uploads completed.")
    video_name = os.path.basename(video_path)
    send_email_notification(video_name)

    mark_row_done(wb, sheet, next_row)


if __name__ == "__main__":
    if settings.TEST_MODE:
        log.info("[Main] TEST_MODE=True => Processing the next row immediately (no scheduling).")
        try:
            process_next_row()
        except Exception as e:
            error_message = f"Program crashed with error:\n{e}"
            log.error(f"CRITICAL ERROR: {error_message}")
            try:
                send_crash_notification(error_message)
            except Exception as email_error:
                log.error(f"[Main] ERROR sending crash notification:\n{email_error}")
            sys.exit(1)
    else:
        log.info("[Main] TEST_MODE=False => Running the scheduler (03:00, 12:00, 18:00 ET).")
        try:
            run_scheduler(process_next_row)
        except Exception as err:
            error_message = f"Unexpected error in run_scheduler:\n{err}"
            log.error(f"CRITICAL ERROR: {error_message}")
            try:
                send_crash_notification(error_message)
            except Exception as email_error:
                log.error(f"[Main] ERROR sending final crash notification:\n{email_error}")
            sys.exit(1)
