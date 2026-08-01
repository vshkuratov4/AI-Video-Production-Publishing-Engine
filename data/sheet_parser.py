"""
Story-prompt spreadsheet reader/writer.

Reads prompts and per-row metadata from the input spreadsheet (see
`EXCEL_FILE_PATH`) and tracks which rows have already been processed.

Sheet layout convention (1-indexed, as in Excel):
  - Row 1: header row (not processed).
  - Rows 2+: one row per video. Columns A-J (1-10) hold up to 10 prompts.
  - Column K (11): "DONE" once the row has been fully processed.
  - Column L (12): timestamp of when the row was posted.

Two libraries are used deliberately for two different jobs: `pandas` for
convenient, vectorized reads of prompt data, and `openpyxl` (the workbook
`pandas.read_excel` doesn't expose for writing) to update the DONE/timestamp
cells and save the file back in place.
"""
import os
from datetime import datetime

import pandas as pd
from openpyxl import load_workbook

from config import settings
from utils.logging_setup import get_logger

log = get_logger(__name__)

DONE_COLUMN = 11  # column K
POSTED_AT_COLUMN = 12  # column L
PROMPT_COLUMN_COUNT = 10


def find_next_unprocessed_row():
    """Find the first sheet row not yet marked DONE.

    Returns:
        tuple | None: `(row_data, next_row, workbook, sheet)` where
            `row_data` is the pandas Series for that row's data, `next_row`
            is its 1-indexed Excel row number, and `workbook`/`sheet` are the
            openpyxl handles needed to later call `mark_row_done`. Returns
            `None` if every row is already marked DONE.

    Raises:
        Exception: If the Excel file can't be opened, or the identified
            row's data can't be read back out of the DataFrame.
    """
    log.info("[Process Row] Searching for next row to process")
    try:
        df = pd.read_excel(settings.EXCEL_FILE_PATH)
        wb = load_workbook(settings.EXCEL_FILE_PATH)
        sheet = wb.active
    except Exception as e:
        raise Exception(f"[Process Row] ERROR: Could not open Excel file.\n{e}")

    next_row = None
    for excel_row_number in range(2, sheet.max_row + 1):
        done_value = sheet.cell(row=excel_row_number, column=DONE_COLUMN).value
        if not (done_value and str(done_value).strip().lower() == "done"):
            next_row = excel_row_number
            break

    if next_row is None:
        log.info("[Process Row] All rows appear to be marked 'DONE'. Nothing to process.")
        return None

    log.info(f"[Process Row] Found an unprocessed row at Excel row {next_row}.")
    try:
        # `df` is 0-indexed and has no header entry (pandas already consumed
        # row 1 as column names), so Excel row 2 maps to df.iloc[0]: offset by 2.
        row_data = df.iloc[next_row - 2]
    except Exception as e:
        raise Exception(f"[Process Row] ERROR reading row {next_row} from the DataFrame.\n{e}")

    return row_data, next_row, wb, sheet


def get_row_folder(next_row):
    """Resolve (and validate) the asset folder for a given row.

    Args:
        next_row: 1-indexed Excel row number.

    Returns:
        str: Path to the row's `Video_<next_row>` folder.

    Raises:
        Exception: If the folder doesn't already exist (folders are expected
            to be pre-created, e.g. via `scripts/create_video_folders.py`).
    """
    folder_path = os.path.join(settings.OUTPUT_BASE_FOLDER, f"Video_{next_row}")
    if not os.path.isdir(folder_path):
        raise Exception(
            f"[Process Row] ERROR: The folder '{folder_path}' doesn't exist. "
            f"Please ensure you created it for row {next_row}."
        )
    return folder_path


def iter_prompts(row_data):
    """Yield each non-empty prompt cell in a row, in column order.

    Args:
        row_data: The pandas Series for one row, as returned by
            `find_next_unprocessed_row`.

    Yields:
        tuple[int, str]: `(column_index, prompt)`, where `column_index` is
        0-indexed (0-9) and corresponds to `Image_<column_index + 1>.jpeg`.
    """
    for col_index in range(PROMPT_COLUMN_COUNT):
        try:
            prompt = row_data.iloc[col_index]
        except Exception as e:
            log.warning(f"[Process Row] ERROR reading cell col={col_index + 1}: {e}")
            continue
        if pd.isna(prompt):
            log.warning(f"[Process Row] Skipping empty cell col={col_index + 1}.")
            continue
        yield col_index, prompt


def mark_row_done(wb, sheet, next_row):
    """Mark a row as DONE with a posted timestamp and save the workbook.

    Args:
        wb: The openpyxl Workbook handle from `find_next_unprocessed_row`.
        sheet: The openpyxl worksheet (active sheet) to update.
        next_row: 1-indexed Excel row number to mark.

    Raises:
        Exception: If saving the workbook back to `EXCEL_FILE_PATH` fails.
    """
    posted_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sheet.cell(row=next_row, column=POSTED_AT_COLUMN, value=posted_time)
    sheet.cell(row=next_row, column=DONE_COLUMN, value="DONE")
    try:
        wb.save(settings.EXCEL_FILE_PATH)
        log.info(f"[Process Row] SUCCESS: Row {next_row} is now marked DONE in the spreadsheet.")
    except Exception as e:
        raise Exception(f"[Process Row] ERROR: Could not save Excel after processing row {next_row}.\n{e}")
