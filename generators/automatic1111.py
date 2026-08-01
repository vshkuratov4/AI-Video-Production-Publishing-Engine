"""
Automatic1111 (Stable Diffusion WebUI) txt2img API client.

Talks to a locally running Automatic1111 instance started with `--api`
(see README prerequisites) to turn a text prompt into a story image.
"""
import base64
import io
import json
import os

import requests
from PIL import Image

from config import settings
from utils.logging_setup import get_logger

log = get_logger(__name__)


def generate_image(prompt, sampler_target, scheduler_target, output_path):
    """Generate one image from a prompt and save it as a JPEG.

    Idempotent: if `output_path` already exists, the API call is skipped
    entirely so re-running the pipeline never regenerates existing images.

    Args:
        prompt: The text-to-image prompt for this row/column.
        sampler_target: Sampler name to request (e.g. "DPM++ 2M").
        scheduler_target: Scheduler name to request (e.g. "Simple").
        output_path: Where to write the resulting JPEG.

    Returns:
        bool: True on success.

    Raises:
        Exception: If the API is unreachable, returns a non-200 response, a
            non-JSON body, no images, or the image fails to save to disk.
    """
    if os.path.exists(output_path):
        log.info(f"[Image Generation] File already exists at {output_path}. Skipping API call.")
        return True

    log.info("[Image Generation] Starting process for a new image")
    log.info(f"[Image Generation] Prompt to use:\n  {prompt}")

    # txt2img payload. Notes on the less-obvious fields:
    #  - cfg_scale=1 + distilled_cfg_scale=15: this pairing is specific to
    #    distilled models (e.g. Flux-style checkpoints) where prompt
    #    adherence is controlled via the distilled guidance scale instead of
    #    the classic CFG scale.
    #  - width/height=720x1280: vertical (Shorts) aspect ratio, matching the
    #    downstream watermark/render pipeline.
    #  - batch_size/n_iter=1: one image per call; the pipeline calls this
    #    function once per prompt column instead of batching.
    payload = {
        "prompt": prompt,
        "steps": 20,
        "sampler_index": sampler_target,
        "scheduler": scheduler_target,
        "batch_size": 1,
        "n_iter": 1,
        "cfg_scale": 1,
        "distilled_cfg_scale": 15,
        "width": 720,
        "height": 1280,
        "enable_hr": False,
        "restore_faces": False,
    }
    log.info("[Image Generation] Sending payload to the API:\n" + json.dumps(payload, indent=4))

    try:
        response = requests.post(settings.AUTOMATIC1111_API_URL, json=payload)
    except Exception as e:
        raise Exception(f"[Image Generation] ERROR: Could not connect to API. Details:\n{e}")

    log.info(f"[Image Generation] API response status code: {response.status_code}")
    if response.status_code != 200:
        raise Exception(
            "[Image Generation] ERROR: Non-200 response from the API. "
            f"Response text:\n{response.text}"
        )

    try:
        result = response.json()
    except json.JSONDecodeError:
        raise Exception(
            "[Image Generation] ERROR: Unable to parse API response as JSON.\n\n"
            f"Raw response:\n{response.text}"
        )

    images = result.get("images", [])
    if not images:
        raise Exception("[Image Generation] ERROR: The API returned no images in the response.")

    # Automatic1111 may silently fall back to different settings (e.g. if the
    # requested sampler/scheduler isn't available on this install), so verify
    # what was actually used and warn -- without failing the run -- on mismatch.
    log.info("[Image Generation] Verifying that the API used our requested settings...")
    used_params = result.get("parameters", {})
    used_sampler = used_params.get("sampler_index")
    used_scheduler = used_params.get("scheduler")
    used_cfg_scale = used_params.get("cfg_scale")
    used_distilled_cfg = used_params.get("distilled_cfg_scale")

    # Some Automatic1111 builds only report the final settings inside the
    # "info" field's JSON-encoded string rather than "parameters" -- fall
    # back to that if the primary fields are missing.
    if (not used_sampler or not used_scheduler or not used_cfg_scale or not used_distilled_cfg) and "info" in result:
        try:
            info_json = json.loads(result["info"])
            if isinstance(info_json, dict):
                used_sampler = used_sampler or info_json.get("sampler_index")
                used_scheduler = used_scheduler or info_json.get("scheduler")
                used_cfg_scale = used_cfg_scale or info_json.get("cfg_scale")
                used_distilled_cfg = used_distilled_cfg or info_json.get("distilled_cfg_scale")
        except Exception:
            pass

    log.info(f"  - Sampler used       : {used_sampler}")
    log.info(f"  - Scheduler used     : {used_scheduler}")
    log.info(f"  - cfg_scale used     : {used_cfg_scale}")
    log.info(f"  - distilled_cfg_scale: {used_distilled_cfg}")

    mismatch_found = False
    if used_sampler != sampler_target:
        log.warning(f"Requested sampler '{sampler_target}', but the API used '{used_sampler}'.")
        mismatch_found = True
    if used_scheduler != scheduler_target:
        log.warning(f"Requested scheduler '{scheduler_target}', but the API used '{used_scheduler}'.")
        mismatch_found = True
    if used_cfg_scale != 1:
        log.warning(f"Requested cfg_scale=1, but the API used {used_cfg_scale}.")
        mismatch_found = True
    if used_distilled_cfg != 15:
        log.warning(f"Requested distilled_cfg_scale=15, but the API used {used_distilled_cfg}.")
        mismatch_found = True

    if not mismatch_found:
        log.info("[Image Generation] SUCCESS: The API matched all requested settings!")
    else:
        log.warning("[Image Generation] One or more API settings differ from what was requested.")

    log.info("[Image Generation] Attempting to save the image to disk...")
    if save_image(images[0], output_path):
        log.info(f"[Image Generation] SUCCESS: The image was saved at:\n  {output_path}")
        return True
    else:
        raise Exception("[Image Generation] ERROR: Failed to save image to disk.")


def save_image(base64_image, output_path):
    """Decode a base64-encoded image and save it as a JPEG.

    Automatic1111 returns generated images as base64 strings (commonly PNG
    data); this always re-encodes to JPEG/RGB so downstream FFmpeg/Resolve
    steps have a single, consistent input format regardless of what the
    generation backend produced.

    Args:
        base64_image: Base64-encoded image data, as returned by the API.
        output_path: Where to write the resulting JPEG.

    Returns:
        bool: True on success.

    Raises:
        Exception: If the data can't be decoded or written to disk.
    """
    try:
        image_data = base64.b64decode(base64_image)
        image = Image.open(io.BytesIO(image_data))
        rgb_image = image.convert("RGB")  # JPEG has no alpha channel; flatten to RGB
        rgb_image.save(output_path, format="JPEG")
        log.info(f"[save_image] Image successfully saved at {output_path}")
        return True
    except Exception as e:
        raise Exception(f"[save_image] ERROR: Could not write the image. Details:\n{e}")
