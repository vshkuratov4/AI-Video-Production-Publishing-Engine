# secrets/

This folder holds every local credential/token file the pipeline reads at
runtime. **Nothing real in this folder is ever committed** -- `.gitignore`
ignores everything here except the `*.example` templates and this file (see
"Git protection" below). Copy a template, strip the `.example` suffix, and
fill in real values; the code never reads the `.example` files themselves.

## What lives here at runtime

| File (git-ignored, created by you) | Read by | Purpose |
|---|---|---|
| `youtube_tokens.txt` | `uploader/youtube.py` (`YOUTUBE_TOKEN_FILE`) | YouTube access + refresh token pair |
| `gmail_token.pickle` | `uploader/gmail_notifier.py` (`GMAIL_TOKEN_FILE`) | Pickled Gmail OAuth credentials |

The pipeline reads OAuth **client** ID/secret from `.env`
(`YOUTUBE_CLIENT_ID`/`YOUTUBE_CLIENT_SECRET`, `GMAIL_CLIENT_ID`/`GMAIL_CLIENT_SECRET`),
not from a `client_secret.json` file. The `*_client_secret.json.example`
templates below are reference copies of the format Google Cloud Console
gives you when you download OAuth credentials, so you know which two fields
to copy into `.env`. Keeping your own real downloaded copy in this folder
afterwards is optional and fine -- it's git-ignored either way.

## 1. YouTube Data API v3 (OAuth client + token)

1. Go to the [Google Cloud Console](https://console.cloud.google.com/) and
   create a project (or pick an existing one).
2. **APIs & Services -> Library**: search for "YouTube Data API v3" and
   enable it.
3. **APIs & Services -> OAuth consent screen**: configure it (External is
   fine for personal use), and add the `https://www.googleapis.com/auth/youtube.upload`
   scope. While the app is in "Testing" status, add your own Google account
   as a test user -- otherwise refresh tokens expire after 7 days.
4. **APIs & Services -> Credentials -> Create Credentials -> OAuth client
   ID**, application type **Desktop app**. Download the resulting JSON --
   this is the shape shown in [`youtube_client_secret.json.example`](youtube_client_secret.json.example).
5. Copy `client_id` and `client_secret` from that download into your `.env`
   as `YOUTUBE_CLIENT_ID` and `YOUTUBE_CLIENT_SECRET`.
6. Run the one-time bootstrap script to perform the interactive consent flow
   and generate the token file:
   ```bash
   python scripts/get_youtube_tokens.py
   ```
   This writes `secrets/youtube_tokens.txt` (format shown in
   [`youtube_tokens.txt.example`](youtube_tokens.txt.example)). After this,
   `uploader/youtube.py` refreshes the access token automatically on every
   run -- you shouldn't need to repeat this step unless the refresh token is
   revoked or expires.

   **Migrating tokens from another machine instead?** Copy
   `youtube_tokens.txt.example` to `youtube_tokens.txt` and replace both
   placeholder values with the real `ACCESS_TOKEN`/`REFRESH_TOKEN` you're
   migrating.

## 2. Gmail API (optional, for success/crash notifications)

1. In the **same or a different** Google Cloud project, enable the
   "Gmail API" (APIs & Services -> Library).
2. Create a **separate** OAuth client (Credentials -> Create Credentials ->
   OAuth client ID -> Desktop app) scoped to `https://www.googleapis.com/auth/gmail.send`.
   Using a distinct client from the YouTube one keeps the two scopes/quotas
   isolated. Download the JSON -- shape shown in
   [`gmail_client_secret.json.example`](gmail_client_secret.json.example).
3. Copy `client_id`/`client_secret` into `.env` as `GMAIL_CLIENT_ID` /
   `GMAIL_CLIENT_SECRET`, and set `NOTIFICATION_EMAIL` to where alerts
   should be sent.
4. Run the bootstrap script:
   ```bash
   python scripts/get_gmail_tokens.py
   ```
   This opens a local browser consent flow and writes the resulting
   credentials to `secrets/gmail_token.pickle`. There's no `.example`
   template for this one -- it's a Python-pickled object, not a
   human-editable format, so it only ever makes sense as machine output from
   the script above.

If you skip this section entirely, leave `NOTIFICATION_EMAIL` empty in
`.env` -- the pipeline logs a warning and skips notifications rather than
failing the run.

## Git protection

`.gitignore` ignores everything under `secrets/` **except** `*.example`
files and this `README.md`, so real credentials can't accidentally be
committed even with a broad `git add`. Verify anytime with:
```bash
git check-ignore -v secrets/youtube_tokens.txt secrets/gmail_token.pickle
```
(both should print a match against `secrets/*` once this repo is under git).
