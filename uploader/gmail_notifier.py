"""
Gmail-based success/crash notifications for the pipeline.

Uses a pickled `google.oauth2.credentials.Credentials` object (obtained once
via `scripts/get_gmail_tokens.py`) to send short status emails so an operator
doesn't have to watch the pipeline's console output to know it worked -- or
that it crashed.
"""
import base64
import pickle
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from google.auth.transport.requests import Request
from googleapiclient.discovery import build

from config import settings
from utils.logging_setup import get_logger

log = get_logger(__name__)


def get_authenticated_gmail_service():
    """Build an authenticated Gmail API client, refreshing the token if needed.

    Returns:
        googleapiclient.discovery.Resource: An authenticated `gmail` v1 API
        client.

    Raises:
        Exception: If the token file is missing, or the credentials are
            invalid and can't be refreshed.
    """
    try:
        with open(settings.GMAIL_TOKEN_FILE, "rb") as token:
            creds = pickle.load(token)
    except FileNotFoundError:
        raise Exception(
            f"[Gmail] No Gmail token found at {settings.GMAIL_TOKEN_FILE}. "
            "Run 'scripts/get_gmail_tokens.py' first."
        )

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            log.info("[Gmail] Token refreshed!")
        else:
            raise Exception("[Gmail] No valid Gmail token found!")
    return build("gmail", "v1", credentials=creds)


def _send(subject, body):
    """Send a plain-text email to the configured notification address.

    Args:
        subject: Email subject line.
        body: Plain-text email body.

    Returns:
        dict | None: The Gmail API's send response, or `None` if
        `NOTIFICATION_EMAIL` isn't configured (notification silently
        skipped rather than failing the whole pipeline run over it).
    """
    if not settings.NOTIFICATION_EMAIL:
        log.warning("[Gmail] NOTIFICATION_EMAIL not configured; skipping email notification.")
        return None

    service = get_authenticated_gmail_service()

    message = MIMEMultipart()
    message["to"] = settings.NOTIFICATION_EMAIL
    message["subject"] = subject
    message.attach(MIMEText(body, "plain"))

    # Gmail's API expects the RFC 2822 message base64url-encoded as a single
    # "raw" field, rather than separate to/subject/body parameters.
    raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
    return service.users().messages().send(userId="me", body={"raw": raw_message}).execute()


def send_email_notification(video_name):
    """Notify the operator that a video was uploaded successfully.

    Args:
        video_name: Filename of the uploaded video, included in the email.

    Raises:
        Exception: If sending the email fails (this is treated as a
            pipeline error by the caller, since a missed notification is
            worth surfacing).
    """
    log.info(f"[Email Notification] Sending email notification for the new video:\n  {video_name}")
    subject = f"Video Uploaded: {video_name}"
    body = f"The video '{video_name}' has been successfully uploaded to YouTube."
    try:
        sent = _send(subject, body)
        if sent:
            log.info(f"[Email Notification] SUCCESS: Email sent. Message ID: {sent['id']}")
    except Exception as e:
        raise Exception(f"[Email Notification] ERROR: Could not send email.\n{e}")


def send_crash_notification(error_message):
    """Notify the operator that the pipeline crashed.

    Unlike `send_email_notification`, failures here are only logged, not
    re-raised -- this is already the pipeline's last-resort error path, so
    a broken notification channel shouldn't mask or replace the original
    crash.

    Args:
        error_message: Description of the error that crashed the pipeline.
    """
    log.info("[Crash Notification] Sending crash notification email...")
    subject = "CRITICAL: Content Video Pipeline Failure"
    body = f"The program encountered a critical error:\n\n{error_message}\n\nPlease investigate immediately."
    try:
        sent = _send(subject, body)
        if sent:
            log.info(f"[Crash Notification] SUCCESS: Crash email sent. Message ID: {sent['id']}")
    except Exception as e:
        log.error(f"[Crash Notification] ERROR: Could not send crash notification.\n{e}")
