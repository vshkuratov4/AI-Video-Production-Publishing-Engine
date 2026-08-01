"""
Central configuration for the content video pipeline.

Every tunable value (paths, API endpoints, OAuth credentials, feature flags)
is sourced from the process environment via `os.getenv`, loaded from a local
`.env` file (see `.env.example` for the full list of supported variables).
Nothing here is hardcoded, so the same code runs against any operator's local
machine, sheet, and Google Cloud project without modification.
"""
import os

from dotenv import load_dotenv

load_dotenv()


def _require(name: str) -> str:
    """Fetch a mandatory environment variable.

    Args:
        name: The environment variable's key.

    Returns:
        The variable's string value.

    Raises:
        RuntimeError: If the variable is unset or empty. Fails fast at import
            time rather than letting the pipeline crash later mid-run with a
            confusing error deep inside a module that needed the value.
    """
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def _bool(name: str, default: bool) -> bool:
    """Fetch an optional boolean environment variable.

    Args:
        name: The environment variable's key.
        default: Value to use if the variable is unset.

    Returns:
        True if the variable's value (case-insensitive) is one of
        "1", "true", "yes", "on"; False otherwise; `default` if unset.
    """
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _list(name: str, default: list) -> list:
    """Fetch an optional comma-separated list environment variable.

    Args:
        name: The environment variable's key.
        default: Value to use if the variable is unset.

    Returns:
        A list of trimmed, non-empty strings split on ",", or `default`.
    """
    value = os.getenv(name)
    if not value:
        return default
    return [item.strip() for item in value.split(",") if item.strip()]


# ------------------------- PATHS ------------------------- #
# BASE_PATH is the operator's local working directory that holds the input
# sheet, generated media, ffmpeg binary, and shared assets (music/outro).
BASE_PATH = _require("BASE_PATH")

# Spreadsheet of story prompts/metadata (one row per video, up to 10 prompt
# columns). Defaults to a professionally named file inside BASE_PATH if the
# operator doesn't override the path explicitly.
EXCEL_FILE_PATH = os.getenv("EXCEL_FILE_PATH", os.path.join(BASE_PATH, "content_schedule.xlsx"))

# Root folder containing one subfolder per row (e.g. "Video_12") where
# generated images and the final rendered video are written.
OUTPUT_BASE_FOLDER = os.getenv("OUTPUT_BASE_FOLDER", os.path.join(BASE_PATH, "content_output"))

# Shared assets (background music, outro clip) referenced by every render.
SHARED_ASSETS_DIR = os.getenv("SHARED_ASSETS_DIR", os.path.join(BASE_PATH, "shared_assets"))
BACKGROUND_MUSIC_FILENAME = os.getenv("BACKGROUND_MUSIC_FILENAME", "background_music.wav")
OUTRO_CLIP_FILENAME = os.getenv("OUTRO_CLIP_FILENAME", "outro_clip.mp4")

FFMPEG_EXE = _require("FFMPEG_EXE")
WATERMARK_PATH = _require("WATERMARK_PATH")
WATERMARK_OVERLAY_WIDTH = int(os.getenv("WATERMARK_OVERLAY_WIDTH", "720"))

# Folder containing DaVinci Resolve's `DaVinciResolveScript` scripting module
# (varies by OS/install; see README prerequisites).
DAVINCI_SCRIPTING_MODULES_PATH = _require("DAVINCI_SCRIPTING_MODULES_PATH")

# ------------------------- IMAGE GENERATION (Automatic1111) ------------------------- #
AUTOMATIC1111_API_URL = os.getenv("AUTOMATIC1111_API_URL", "http://127.0.0.1:7860/sdapi/v1/txt2img")
CHOSEN_SAMPLER = os.getenv("CHOSEN_SAMPLER", "DPM++ 2M")
CHOSEN_SCHEDULER = os.getenv("CHOSEN_SCHEDULER", "Simple")

# ------------------------- YOUTUBE OAUTH ------------------------- #
YOUTUBE_CLIENT_ID = _require("YOUTUBE_CLIENT_ID")
YOUTUBE_CLIENT_SECRET = _require("YOUTUBE_CLIENT_SECRET")
YOUTUBE_TOKEN_FILE = os.getenv("YOUTUBE_TOKEN_FILE", os.path.join("secrets", "youtube_tokens.txt"))

# ------------------------- YOUTUBE UPLOAD METADATA ------------------------- #
# Placeholder/template copy for the portfolio version of this pipeline.
# Override these in .env with real marketing copy for production use.
YOUTUBE_VIDEO_TITLE = os.getenv("YOUTUBE_VIDEO_TITLE", "[Video Title] #shorts")
YOUTUBE_VIDEO_DESCRIPTION = os.getenv(
    "YOUTUBE_VIDEO_DESCRIPTION",
    "[Video description placeholder]\n\n[Call to action placeholder] #shorts",
)
YOUTUBE_VIDEO_TAGS = _list(
    "YOUTUBE_VIDEO_TAGS",
    ["shorts", "content", "video", "automation", "ai generated"],
)
YOUTUBE_PRIVACY_STATUS = os.getenv("YOUTUBE_PRIVACY_STATUS", "public")

# ------------------------- GMAIL OAUTH ------------------------- #
GMAIL_CLIENT_ID = os.getenv("GMAIL_CLIENT_ID", "")
GMAIL_CLIENT_SECRET = os.getenv("GMAIL_CLIENT_SECRET", "")
GMAIL_TOKEN_FILE = os.getenv("GMAIL_TOKEN_FILE", os.path.join("secrets", "gmail_token.pickle"))
NOTIFICATION_EMAIL = os.getenv("NOTIFICATION_EMAIL", "")

# ------------------------- SCHEDULING / MODE ------------------------- #
# True => process the next row immediately (used for local testing/manual runs).
# False => run the 03:00/12:00/18:00 America/New_York scheduler loop.
TEST_MODE = _bool("TEST_MODE", True)

# ------------------------- LOGGING ------------------------- #
LOG_DIR = os.getenv("LOG_DIR", "logs")
