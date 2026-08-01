"""
One-time bootstrap: performs the YouTube OAuth consent flow and writes the
resulting access/refresh token pair to disk.

The pipeline itself (`uploader/youtube.py`) never performs the interactive
consent flow -- it only refreshes tokens produced here. Re-run this script
whenever the refresh token is revoked or expires.

Usage:
    python scripts/get_youtube_tokens.py
"""
import os
import sys
import webbrowser

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import settings  # noqa: E402

# "out of band" redirect: the auth code is shown on Google's confirmation
# page for the user to copy/paste, rather than requiring a local web server
# to catch a redirect (simpler for a one-off CLI bootstrap script).
REDIRECT_URI = "urn:ietf:wg:oauth:2.0:oob"
AUTH_URL = (
    "https://accounts.google.com/o/oauth2/auth?"
    f"client_id={settings.YOUTUBE_CLIENT_ID}&"
    f"redirect_uri={REDIRECT_URI}&"
    "response_type=code&"
    "scope=https://www.googleapis.com/auth/youtube.upload&"
    "access_type=offline&"  # required to receive a refresh_token, not just an access_token
    "prompt=consent"
)


def main():
    """Run the interactive consent flow and persist the resulting tokens."""
    print("\nOpening Google authorization URL in your browser...")
    webbrowser.open(AUTH_URL)
    print("\nIf the browser doesn't open, copy and paste this URL into your browser:\n", AUTH_URL)

    authorization_code = input("\nPaste the authorization code here (from the browser): ").strip()

    data = {
        "client_id": settings.YOUTUBE_CLIENT_ID,
        "client_secret": settings.YOUTUBE_CLIENT_SECRET,
        "redirect_uri": REDIRECT_URI,
        "grant_type": "authorization_code",
        "code": authorization_code,
    }
    response = requests.post("https://oauth2.googleapis.com/token", data=data)
    tokens = response.json()

    if "access_token" not in tokens:
        print("\nERROR: Failed to get access token. Check the response below.")
        print(tokens)
        sys.exit(1)

    os.makedirs(os.path.dirname(settings.YOUTUBE_TOKEN_FILE), exist_ok=True)
    with open(settings.YOUTUBE_TOKEN_FILE, "w") as f:
        f.write(f"ACCESS_TOKEN={tokens.get('access_token')}\n")
        f.write(f"REFRESH_TOKEN={tokens.get('refresh_token')}\n")

    print(f"\nYouTube API tokens saved to '{settings.YOUTUBE_TOKEN_FILE}'!")


if __name__ == "__main__":
    main()
