"""
YouTube Data API v3 authentication, token auto-refresh, and video upload.

Uses a long-lived refresh token (obtained once via
`scripts/get_youtube_tokens.py`) to mint short-lived access tokens on demand,
so the pipeline can run unattended without repeating the interactive OAuth
consent flow.
"""
import os

import requests
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from config import settings
from utils.logging_setup import get_logger

log = get_logger(__name__)

TOKEN_URL = "https://oauth2.googleapis.com/token"


class TokenRefreshError(Exception):
    """Raised when the YouTube OAuth token cannot be refreshed by any method.

    Distinguishes an auth-specific failure (refresh token revoked/expired,
    bad client credentials) from other runtime errors, so callers can react
    differently -- e.g. surface a targeted "re-authenticate" message instead
    of a generic crash report.
    """


def _load_tokens():
    """Load the ACCESS_TOKEN and REFRESH_TOKEN from the token file.

    Returns:
        tuple[str, str]: `(access_token, refresh_token)`.

    Raises:
        Exception: If the token file is missing or doesn't contain both
            tokens (run `scripts/get_youtube_tokens.py` to (re)create it).
    """
    if not os.path.exists(settings.YOUTUBE_TOKEN_FILE):
        raise Exception(
            f"ERROR: YouTube token file not found at {settings.YOUTUBE_TOKEN_FILE}. "
            "Run 'scripts/get_youtube_tokens.py' first."
        )

    access_token = None
    refresh_token = None
    with open(settings.YOUTUBE_TOKEN_FILE, "r", encoding="utf-8") as file:
        for line in file.readlines():
            if line.startswith("ACCESS_TOKEN="):
                access_token = line.split("=", 1)[1].strip()
            elif line.startswith("REFRESH_TOKEN="):
                refresh_token = line.split("=", 1)[1].strip()

    if not access_token or not refresh_token:
        raise Exception(
            f"ERROR: No tokens found in {settings.YOUTUBE_TOKEN_FILE}. "
            "Run 'scripts/get_youtube_tokens.py' again."
        )
    return access_token, refresh_token


def _persist_tokens(access_token, refresh_token):
    """Overwrite the token file with a (possibly refreshed) token pair.

    Args:
        access_token: The current short-lived access token.
        refresh_token: The long-lived refresh token (unchanged across
            refreshes, but re-written for a self-contained file).
    """
    with open(settings.YOUTUBE_TOKEN_FILE, "w", encoding="utf-8") as f:
        f.write(f"ACCESS_TOKEN={access_token}\n")
        f.write(f"REFRESH_TOKEN={refresh_token}\n")


def _manual_refresh(refresh_token):
    """Refresh the access token via a direct POST to Google's token endpoint.

    This is the fallback path used when the standard `google-auth` refresh
    (`Credentials.refresh`) fails with `invalid_grant` -- which in practice
    has occasionally happened even with a technically-valid refresh token.
    Hitting the token endpoint directly sidesteps whatever `google-auth` is
    tripping over.

    Args:
        refresh_token: The long-lived refresh token.

    Returns:
        str: The newly minted access token.

    Raises:
        TokenRefreshError: If Google's token endpoint doesn't return a new
            access token (refresh token likely revoked/expired).
    """
    data = {
        "client_id": settings.YOUTUBE_CLIENT_ID,
        "client_secret": settings.YOUTUBE_CLIENT_SECRET,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }
    resp = requests.post(TOKEN_URL, data=data)
    new_creds = resp.json()

    if "access_token" not in new_creds:
        raise TokenRefreshError(f"Manual token refresh failed: {new_creds}")

    new_access_token = new_creds["access_token"]
    _persist_tokens(new_access_token, refresh_token)
    log.info("[YouTube] Token manually refreshed successfully!")
    return new_access_token


def _refresh_credentials(creds, refresh_token):
    """Refresh expired/invalid credentials, falling back to a manual refresh.

    Args:
        creds: The (expired/invalid) `google.oauth2.credentials.Credentials`.
        refresh_token: The long-lived refresh token, used only if the
            standard refresh fails and a manual retry is needed.

    Returns:
        Credentials: A valid, refreshed credentials object.

    Raises:
        TokenRefreshError: If neither the standard nor the manual refresh
            succeeds.
    """
    try:
        creds.refresh(Request())
        _persist_tokens(creds.token, creds.refresh_token)
        log.info("[YouTube] Standard token refresh successful!")
        return creds
    except RefreshError as e:
        if "invalid_grant" not in str(e):
            raise TokenRefreshError(f"Could not refresh token: {e}")
        log.warning("[YouTube] Standard refresh failed (invalid_grant). Trying manual refresh...")
        new_access_token = _manual_refresh(refresh_token)
        return Credentials(
            token=new_access_token,
            refresh_token=refresh_token,
            client_id=settings.YOUTUBE_CLIENT_ID,
            client_secret=settings.YOUTUBE_CLIENT_SECRET,
            token_uri=TOKEN_URL,
        )


def get_authenticated_youtube_service():
    """Build an authenticated YouTube Data API v3 client.

    Loads the stored token pair, and transparently refreshes them (via
    `_refresh_credentials`) if the access token has expired.

    Returns:
        googleapiclient.discovery.Resource: An authenticated `youtube` v3
        API client, ready for calls like `.videos().insert(...)`.

    Raises:
        TokenRefreshError: If the token is expired/invalid and can't be
            refreshed.
    """
    access_token, refresh_token = _load_tokens()
    creds = Credentials(
        token=access_token,
        refresh_token=refresh_token,
        client_id=settings.YOUTUBE_CLIENT_ID,
        client_secret=settings.YOUTUBE_CLIENT_SECRET,
        token_uri=TOKEN_URL,
    )

    if creds.expired or not creds.valid:
        log.info("[YouTube] Token expired or invalid. Attempting to refresh...")
        creds = _refresh_credentials(creds, refresh_token)

    return build("youtube", "v3", credentials=creds)


def upload_video_to_youtube(video_path, made_for_kids=False):
    """Upload a rendered video to YouTube as a Short.

    Title/description/tags are sourced from `config.settings` (placeholder
    copy by default -- see `.env.example` to configure real marketing copy
    for production use). The upload uses resumable, chunked transfer so
    large video files don't need to fit in memory at once and can tolerate
    transient network interruptions mid-upload.

    Args:
        video_path: Path to the final rendered `.mov`/`.mp4` file.
        made_for_kids: Whether to mark the upload as
            "Self-declared made for kids". The pipeline uploads each video
            twice: once with this False, once with it True.

    Returns:
        dict: The YouTube API's video-insert response (includes the new
        video's `id`) once the upload completes.

    Raises:
        Exception: If any chunk of the upload fails.
    """
    log.info(f"[YouTube Upload] Preparing to upload video:\n  {video_path}")
    youtube = get_authenticated_youtube_service()

    body = {
        "snippet": {
            "title": settings.YOUTUBE_VIDEO_TITLE,
            "description": settings.YOUTUBE_VIDEO_DESCRIPTION,
            "tags": settings.YOUTUBE_VIDEO_TAGS,
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        },
        "status": {
            "privacyStatus": settings.YOUTUBE_PRIVACY_STATUS,
            "selfDeclaredMadeForKids": made_for_kids,
        },
    }
    # chunksize=-1 => upload in a single chunk sized to the whole file, but
    # still through the resumable protocol so `next_chunk()` can retry on
    # transient failures without restarting the upload from byte 0.
    media = MediaFileUpload(video_path, chunksize=-1, resumable=True, mimetype="video/*")

    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        try:
            log.info("[YouTube Upload] Uploading... Please wait for next_chunk to complete.")
            status, response = request.next_chunk()
            if response is not None:
                log.info(
                    f"[YouTube Upload] SUCCESS: Video uploaded! Video ID: {response['id']} | "
                    f"Kids: {made_for_kids}"
                )
                return response
        except Exception as e:
            raise Exception(f"[YouTube Upload] ERROR during upload:\n{e}")
