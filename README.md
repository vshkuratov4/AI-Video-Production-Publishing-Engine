# Content Video Automation Pipeline

An end-to-end orchestration pipeline that turns rows in a spreadsheet into
published, watermarked short-form videos: text-to-image generation, video
assembly and rendering, and multi-account publishing, coordinated by a single
Python process with no manual intervention between steps.

## Overview

The system automates the full production cycle for short-form vertical video
content:

1. **Ingest** — read the next unprocessed row of prompts/metadata from an
   Excel-based content schedule.
2. **Generate** — turn each prompt into a still image via a local Stable
   Diffusion (Automatic1111) REST API, with idempotent, resumable generation.
3. **Post-process** — composite a watermark onto each image and encode it as
   a short video clip via FFmpeg.
4. **Assemble & render** — drive DaVinci Resolve's scripting API to build a
   timeline from the clips plus background music and a fixed outro, then
   render the final vertical-format video.
5. **Publish** — upload the rendered video to YouTube through the Data API
   v3, including a self-declared "made for kids" variant, with automatic
   OAuth token refresh (including a manual fallback path for edge-case
   refresh failures).
6. **Notify & record** — send a success or failure email via the Gmail API,
   and write the row's completion status and timestamp back into the
   spreadsheet, which doubles as the pipeline's persistent state store.

The pipeline is designed to run either as a one-shot process (`TEST_MODE`)
or as a long-running scheduler that wakes up at fixed times per day and
processes exactly one row per invocation, so it can be left running
unattended against a queue of content.

There is no web frontend or database server in this project by design: the
spreadsheet is the system of record, and every external integration (image
generation, non-linear editing, video publishing, email) is a local process
or a well-defined third-party API rather than infrastructure this codebase
owns.

## System Architecture

```mermaid
flowchart TB
    subgraph OP["Operator Machine"]
        MAIN["main.py<br/>entry point"]
        SCHED["utils/scheduler.py<br/>03:00 / 12:00 / 18:00 ET loop"]
        PARSE["data/sheet_parser.py"]
        GEN["generators/automatic1111.py"]
        WM["media_processing/watermark.py"]
        EDIT["editing/davinci_resolve.py"]
        YT["uploader/youtube.py"]
        GM["uploader/gmail_notifier.py"]
        SHEET[("content_schedule.xlsx")]
        LOGS[("logs/pipeline.log")]
        SECRETS[("secrets/ - tokens & client credentials")]
    end

    subgraph LOCAL["Local Services"]
        A1111["Automatic1111 REST API<br/>127.0.0.1:7860"]
        FFMPEG["FFmpeg binary"]
        RESOLVE["DaVinci Resolve Studio<br/>Scripting API"]
    end

    subgraph CLOUD["External Cloud APIs"]
        YTAPI["YouTube Data API v3"]
        GMAILAPI["Gmail API"]
    end

    MAIN --> SCHED
    SCHED --> PARSE
    PARSE <--> SHEET
    PARSE --> GEN
    GEN -- "txt2img payload" --> A1111
    A1111 -- "base64 image" --> GEN
    GEN --> WM
    WM --> FFMPEG
    WM --> EDIT
    EDIT --> RESOLVE
    RESOLVE -- "rendered .mov" --> EDIT
    EDIT --> YT
    YT <-- "OAuth token refresh" --> SECRETS
    YT --> YTAPI
    YT --> GM
    GM <-- "pickled credentials" --> SECRETS
    GM --> GMAILAPI
    MAIN -.-> LOGS
```

### Per-row data lifecycle

```mermaid
sequenceDiagram
    participant M as main.py
    participant SH as content_schedule.xlsx
    participant A1 as Automatic1111 API
    participant FF as FFmpeg
    participant DR as DaVinci Resolve
    participant YT as YouTube Data API v3
    participant GM as Gmail API

    M->>SH: find next row not marked DONE
    SH-->>M: row data + row number

    loop up to 10 prompts
        M->>A1: POST txt2img payload
        A1-->>M: base64-encoded image
        M->>M: decode + save Image_N.jpeg
    end

    loop 10 images
        M->>FF: watermark overlay + encode 3s clip
        FF-->>M: Image_N_3s.mp4
    end

    M->>DR: create project + timeline
    M->>DR: append clips, background music, outro
    M->>DR: queue render job
    DR-->>M: Video_<row>.mov

    M->>YT: request authenticated client
    alt token still valid
        YT-->>M: authenticated client
    else expired - standard refresh
        M->>YT: Credentials.refresh()
        alt succeeds
            YT-->>M: refreshed access token
        else invalid_grant
            M->>YT: manual POST to token endpoint
            YT-->>M: refreshed access token
        end
    end

    M->>YT: upload (regular Short)
    M->>YT: upload (made-for-kids variant)
    M->>GM: send success notification
    M->>SH: mark row DONE + timestamp
```

### Row processing states

```mermaid
stateDiagram-v2
    [*] --> Unprocessed
    Unprocessed --> GeneratingImages: images missing
    Unprocessed --> Rendering: all 10 images already exist
    GeneratingImages --> Rendering: generation complete
    Rendering --> Uploading: render succeeds
    Uploading --> Notifying: both uploads succeed
    Notifying --> Done: row marked DONE in sheet
    Done --> [*]

    GeneratingImages --> Crashed: exception
    Rendering --> Crashed: exception
    Uploading --> Crashed: exception
    Crashed --> CrashNotified: send_crash_notification()
    CrashNotified --> [*]
```

## Key Features & Engineering Highlights

- **Idempotent, resumable image generation** — `generators/automatic1111.py`
  skips any image that already exists on disk, so a crash mid-row can be
  re-run without wasting generation time or producing duplicate API calls.
- **Dual-path OAuth token refresh** — `uploader/youtube.py` attempts the
  standard `google-auth` credential refresh first, then falls back to a
  manual POST against Google's token endpoint on `invalid_grant`, raising a
  dedicated `TokenRefreshError` so authentication failures are distinguishable
  from other runtime errors.
- **Resumable, chunked uploads** — video uploads use `MediaFileUpload` with
  `resumable=True`, iterating `next_chunk()` so large renders don't need to
  be buffered in memory and can tolerate transient network interruptions.
- **Fail-fast configuration validation** — `config/settings.py` validates
  required environment variables at import time (`RuntimeError` on missing
  values) rather than surfacing a cryptic failure deep inside a module mid-run.
- **Structured, rotating logs** — every module logs through a shared
  `logging` configuration (console + `RotatingFileHandler`, 5 MB × 5 backups)
  instead of ad hoc `print` statements, giving a durable audit trail per run.
- **Spreadsheet as the state store** — row completion state (`DONE` flag +
  posted timestamp) is written back into the same workbook that supplies the
  prompts, so the pipeline has no separate database to provision, migrate, or
  back up.
- **Tiered scheduler loop** — `utils/scheduler.py` computes the next of three
  fixed daily posting slots (America/New_York) and sleeps in hour-then-minute
  increments, logging periodic countdowns instead of busy-polling.
- **Clean separation of concerns** — each external integration (image
  generation, watermarking, non-linear editing, video publishing, email) is
  isolated in its own module behind a small function-level interface, with no
  cross-module reach-through into another module's internals.
- **No hardcoded credentials** — every path, API endpoint, OAuth client
  ID/secret, and piece of upload metadata is sourced from the environment;
  `secrets/` holds only local runtime token/credential files and is
  git-ignored by default (with `.example` templates tracked for reference).

## Tech Stack

| Category | Technology | Purpose |
|---|---|---|
| Language | Python 3.11+ | Core implementation language (uses `zoneinfo`) |
| Data ingestion | pandas, openpyxl | Reading prompts and writing row completion state to the `.xlsx` workbook |
| Image processing | Pillow | Decoding/re-encoding generated images to JPEG |
| Media processing | FFmpeg (subprocess) | Watermark compositing and clip encoding |
| Non-linear editing | DaVinci Resolve Studio Scripting API | Timeline assembly, render queue automation |
| Image generation | Automatic1111 (Stable Diffusion WebUI) REST API | txt2img inference |
| Google integration | google-api-python-client, google-auth, google-auth-oauthlib | YouTube Data API v3 and Gmail API clients, OAuth credential handling |
| HTTP | requests | Direct REST calls (txt2img, manual OAuth token refresh) |
| Configuration | python-dotenv | Loading `.env` into the process environment |
| Logging | Python standard `logging` (`RotatingFileHandler`) | Structured console + file logging |
| Data store | Excel workbook (`content_schedule.xlsx`) | System of record for prompts and row completion state — no database server |
| External APIs | YouTube Data API v3, Gmail API | Video publishing, email notifications |

## Project Structure

```
main.py                       # Entry point: orchestrates the full per-row pipeline
config/
  settings.py                 # Environment-driven configuration, fail-fast validation
data/
  sheet_parser.py             # Spreadsheet reads, row completion tracking
generators/
  automatic1111.py            # Automatic1111 txt2img client
media_processing/
  watermark.py                # FFmpeg watermark overlay + clip encoding
editing/
  davinci_resolve.py          # DaVinci Resolve scripting: timeline + render
uploader/
  youtube.py                  # YouTube auth, token refresh, upload
  gmail_notifier.py           # Success/crash email notifications
utils/
  logging_setup.py            # Shared logging configuration
  scheduler.py                # Fixed-time daily posting scheduler
scripts/
  get_youtube_tokens.py       # One-time YouTube OAuth bootstrap
  get_gmail_tokens.py         # One-time Gmail OAuth bootstrap
  create_video_folders.py     # Bulk-creates per-row asset folders
secrets/                      # Local credential/token files (git-ignored; .example templates tracked)
logs/                         # Rotating log files (git-ignored)
```

## Local Setup & Getting Started

### Prerequisites

- Python 3.11+
- [FFmpeg](https://ffmpeg.org/) available locally
- [Automatic1111 (stable-diffusion-webui)](https://github.com/AUTOMATIC1111/stable-diffusion-webui)
  running with the API flag enabled (e.g. `webui.sh --api --listen`)
- **DaVinci Resolve Studio** (the paid edition — the scripting API is not
  available in the free edition), running with external scripting enabled
  (Preferences → System → General → "External scripting using")
- A Google Cloud project with the **YouTube Data API v3** enabled and an
  OAuth 2.0 Desktop-app client
- (Optional) a second Google Cloud OAuth client with the **Gmail API**
  enabled, for success/crash email notifications

### 1. Clone and install dependencies

```bash
git clone <repository-url>
cd <repository-directory>

python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure the environment

```bash
cp .env.example .env
```

Edit `.env` with your real paths, API endpoint, and OAuth client
credentials — see [Configuration](#configuration--environment-variables)
below for the full reference.

### 3. Provision OAuth credentials

Follow [`secrets/README.md`](secrets/README.md) for the full Google Cloud
Console walkthrough (project creation, API enablement, OAuth consent
screen, Desktop client creation). Then run the one-time bootstrap scripts:

```bash
python scripts/get_youtube_tokens.py   # writes secrets/youtube_tokens.txt
python scripts/get_gmail_tokens.py     # writes secrets/gmail_token.pickle (optional)
```

### 4. Prepare the content schedule and asset folders

- Create `content_schedule.xlsx` (path set via `EXCEL_FILE_PATH`) with up to
  10 prompt columns per row.
- Pre-create the per-row output folders:
  ```bash
  python scripts/create_video_folders.py 1100
  ```
- Place `background_music.wav` and `outro_clip.mp4` (filenames configurable
  via `.env`) in `SHARED_ASSETS_DIR`.

### 5. Run the pipeline

Ensure Automatic1111 and DaVinci Resolve Studio are both running, then:

```bash
python main.py
```

With `TEST_MODE=True`, this processes the next unprocessed row immediately.
Set `TEST_MODE=False` to run continuously on the 03:00 / 12:00 / 18:00
America/New_York schedule.

## Configuration & Environment Variables

All configuration is environment-driven (`config/settings.py`, loaded via
`python-dotenv`). Copy `.env.example` to `.env` and populate it — required
variables raise a `RuntimeError` at startup if left unset.

| Variable | Required | Default | Description |
|---|---|---|---|
| `BASE_PATH` | Yes | — | Root working directory for local paths |
| `EXCEL_FILE_PATH` | No | `<BASE_PATH>/content_schedule.xlsx` | Path to the content schedule workbook |
| `OUTPUT_BASE_FOLDER` | No | `<BASE_PATH>/content_output` | Root folder for per-row generated assets |
| `SHARED_ASSETS_DIR` | No | `<BASE_PATH>/shared_assets` | Folder holding shared background music / outro clip |
| `BACKGROUND_MUSIC_FILENAME` | No | `background_music.wav` | Filename within `SHARED_ASSETS_DIR` |
| `OUTRO_CLIP_FILENAME` | No | `outro_clip.mp4` | Filename within `SHARED_ASSETS_DIR` |
| `FFMPEG_EXE` | Yes | — | Path to the FFmpeg executable |
| `WATERMARK_PATH` | Yes | — | Path to the watermark image (PNG) |
| `WATERMARK_OVERLAY_WIDTH` | No | `720` | Watermark width in pixels (height auto-scaled) |
| `DAVINCI_SCRIPTING_MODULES_PATH` | Yes | — | Path to DaVinci Resolve's `Scripting/Modules` folder |
| `AUTOMATIC1111_API_URL` | No | `http://127.0.0.1:7860/sdapi/v1/txt2img` | Automatic1111 txt2img endpoint |
| `CHOSEN_SAMPLER` | No | `DPM++ 2M` | Sampler requested from Automatic1111 |
| `CHOSEN_SCHEDULER` | No | `Simple` | Scheduler requested from Automatic1111 |
| `YOUTUBE_CLIENT_ID` | Yes | — | YouTube OAuth client ID |
| `YOUTUBE_CLIENT_SECRET` | Yes | — | YouTube OAuth client secret |
| `YOUTUBE_TOKEN_FILE` | No | `secrets/youtube_tokens.txt` | Path to the stored access/refresh token pair |
| `YOUTUBE_VIDEO_TITLE` | No | `[Video Title] #shorts` | Upload title |
| `YOUTUBE_VIDEO_DESCRIPTION` | No | `[Video description placeholder]` | Upload description |
| `YOUTUBE_VIDEO_TAGS` | No | `shorts,content,video,automation,ai generated` | Comma-separated upload tags |
| `YOUTUBE_PRIVACY_STATUS` | No | `public` | Upload privacy status |
| `GMAIL_CLIENT_ID` | No | `""` | Gmail OAuth client ID (for notifications) |
| `GMAIL_CLIENT_SECRET` | No | `""` | Gmail OAuth client secret |
| `GMAIL_TOKEN_FILE` | No | `secrets/gmail_token.pickle` | Path to pickled Gmail credentials |
| `NOTIFICATION_EMAIL` | No | `""` | Recipient for success/crash emails; notifications skipped if empty |
| `TEST_MODE` | No | `True` | `True`: process one row immediately. `False`: run the scheduler |
| `LOG_DIR` | No | `logs` | Directory for rotating log files |

## Troubleshooting

**YouTube OAuth token expired / `invalid_grant`**
`uploader/youtube.py` refreshes the access token automatically on every run.
If the standard refresh fails with `invalid_grant`, it falls back to a
manual token-endpoint refresh using `YOUTUBE_CLIENT_ID` /
`YOUTUBE_CLIENT_SECRET`. If that also fails, the refresh token itself has
likely been revoked or expired — Google OAuth clients in "Testing" status
expire refresh tokens after 7 days. Re-run `scripts/get_youtube_tokens.py`
to re-authenticate, or publish the OAuth consent screen to "In production"
to avoid the 7-day expiry.

**`DaVinciResolveScript` import fails**
DaVinci Resolve Studio must already be running before `main.py` starts, and
`DAVINCI_SCRIPTING_MODULES_PATH` must point at the correct
`Scripting/Modules` folder for the current OS/install.

**Automatic1111 connection refused**
Confirm the WebUI was launched with `--api` and that
`AUTOMATIC1111_API_URL` matches its actual host/port.

**Gmail notifications silently skipped**
`NOTIFICATION_EMAIL` is empty, or `secrets/gmail_token.pickle` is missing —
set the former in `.env` and run `scripts/get_gmail_tokens.py` for the latter.

## Security

- No credentials are hardcoded anywhere in source; everything is read from
  environment variables (see [Configuration](#configuration--environment-variables)).
- `secrets/` holds only local runtime token/credential files and is
  git-ignored; see [`secrets/README.md`](secrets/README.md) for provisioning
  instructions and the `.example` templates.
- `uploader/youtube.py` and `uploader/gmail_notifier.py` never log token or
  credential values, only operation status.

## License

Proprietary — see [LICENSE](LICENSE).
