"""
One-off utility: bulk-creates the per-row asset folders (Video_1..Video_N)
under OUTPUT_BASE_FOLDER, ahead of running the pipeline.

Usage:
    python scripts/create_video_folders.py [count]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import settings  # noqa: E402

DEFAULT_FOLDER_COUNT = 1100


def main():
    """Create `Video_1` through `Video_<count>` under `OUTPUT_BASE_FOLDER`.

    Args (via `sys.argv[1]`):
        count: Number of folders to create (default `DEFAULT_FOLDER_COUNT`).
    """
    count = int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_FOLDER_COUNT

    os.makedirs(settings.OUTPUT_BASE_FOLDER, exist_ok=True)
    print(f"Created main folder: {settings.OUTPUT_BASE_FOLDER}")

    for i in range(1, count + 1):
        folder_path = os.path.join(settings.OUTPUT_BASE_FOLDER, f"Video_{i}")
        try:
            os.makedirs(folder_path, exist_ok=True)
            print(f"Successfully created: {folder_path}")
        except Exception as e:
            print(f"ERROR: Failed to create subfolder Video_{i}. Reason: {e}")

    print(f"All folders from Video_1 to Video_{count} should now be inside: {settings.OUTPUT_BASE_FOLDER}")


if __name__ == "__main__":
    main()
