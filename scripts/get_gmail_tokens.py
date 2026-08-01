"""
One-time bootstrap: performs the Gmail OAuth consent flow and writes the
resulting credentials to disk for use by `uploader/gmail_notifier.py`.

Usage:
    python scripts/get_gmail_tokens.py
"""
import os
import pickle
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import settings  # noqa: E402

SCOPES = ["https://www.googleapis.com/auth/gmail.send"]
REDIRECT_URI = "http://localhost"


def main():
    """Run the interactive consent flow and pickle the resulting credentials."""
    if not settings.GMAIL_CLIENT_ID or not settings.GMAIL_CLIENT_SECRET:
        print("ERROR: Set GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET in .env first.")
        sys.exit(1)

    flow = InstalledAppFlow.from_client_config(
        {
            "installed": {
                "client_id": settings.GMAIL_CLIENT_ID,
                "client_secret": settings.GMAIL_CLIENT_SECRET,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [REDIRECT_URI],
            }
        },
        SCOPES,
    )
    # Spins up a temporary local server to catch the OAuth redirect --
    # simpler than the "out of band" flow since Gmail's client type supports it.
    creds = flow.run_local_server(port=0)

    os.makedirs(os.path.dirname(settings.GMAIL_TOKEN_FILE), exist_ok=True)
    with open(settings.GMAIL_TOKEN_FILE, "wb") as token:
        pickle.dump(creds, token)

    print(f"Gmail authentication successful! Token saved to '{settings.GMAIL_TOKEN_FILE}'.")


if __name__ == "__main__":
    main()
