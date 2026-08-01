"""
Posting scheduler.

When the pipeline isn't in `TEST_MODE`, it should post at fixed times each
day rather than continuously -- this module blocks until the next scheduled
slot (03:00, 12:00, or 18:00 America/New_York) and then triggers processing.
"""
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from uploader.gmail_notifier import send_crash_notification
from utils.logging_setup import get_logger

log = get_logger(__name__)

SCHEDULE_HOURS = [3, 12, 18]


def get_next_post_time(current_time):
    """Compute the next scheduled posting time after `current_time`.

    Args:
        current_time: A timezone-aware `datetime` in America/New_York.

    Returns:
        datetime: The next time in `SCHEDULE_HOURS` that is strictly after
        `current_time` -- rolling over to the first slot tomorrow if every
        slot for today has already passed.
    """
    today = current_time.date()
    scheduled_times = [
        datetime.combine(today, datetime.min.time()).replace(hour=h, tzinfo=current_time.tzinfo)
        for h in SCHEDULE_HOURS
    ]
    for scheduled in scheduled_times:
        if current_time < scheduled:
            return scheduled
    tomorrow = today + timedelta(days=1)
    return datetime.combine(tomorrow, datetime.min.time()).replace(
        hour=SCHEDULE_HOURS[0], tzinfo=current_time.tzinfo
    )


def run_scheduler(process_next_row):
    """Block until each scheduled slot, then process one row, forever.

    Sleeps in hour-long increments while more than an hour remains, then
    minute-long increments under an hour, to avoid a tight polling loop
    while still logging periodic countdown updates. On any exception from
    `process_next_row`, sends a crash notification and exits the process
    (rather than looping again in a possibly-broken state).

    Args:
        process_next_row: Zero-argument callable that processes one sheet
            row end-to-end (generate -> render -> upload -> notify -> mark
            done). Passed in rather than imported directly to avoid a
            circular import with `main`.
    """
    eastern = ZoneInfo("America/New_York")
    while True:
        current_time = datetime.now(eastern)
        next_post = get_next_post_time(current_time)
        diff = next_post - current_time

        while diff.total_seconds() > 3600:
            hours = int(diff.total_seconds() // 3600)
            log.info(
                f"[Scheduler] Next post at {next_post.strftime('%Y-%m-%d %H:%M:%S %Z')}. "
                f"Time remaining: {hours} hour(s)."
            )
            time.sleep(3600)
            current_time = datetime.now(eastern)
            diff = next_post - current_time

        while diff.total_seconds() > 60:
            minutes = int(diff.total_seconds() // 60)
            log.info(
                f"[Scheduler] Next post at {next_post.strftime('%Y-%m-%d %H:%M:%S %Z')}. "
                f"Time remaining: {minutes} minute(s)."
            )
            time.sleep(60)
            current_time = datetime.now(eastern)
            diff = next_post - current_time

        if diff.total_seconds() > 0:
            log.info(
                f"[Scheduler] Less than a minute until the scheduled post at "
                f"{next_post.strftime('%Y-%m-%d %H:%M:%S %Z')}."
            )
            time.sleep(diff.total_seconds())

        log.info(
            f"[Scheduler] It's now {datetime.now(eastern).strftime('%Y-%m-%d %H:%M:%S %Z')}. "
            f"Initiating post process..."
        )
        try:
            process_next_row()
        except Exception as e:
            error_message = f"Program crashed with error:\n{e}"
            log.error(f"CRITICAL ERROR: {error_message}")
            try:
                send_crash_notification(error_message)
            except Exception as email_error:
                log.error(f"[Scheduler] ERROR while sending crash notification:\n{email_error}")
            sys.exit(1)
