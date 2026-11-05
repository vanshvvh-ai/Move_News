"""
exporters/sheets.py
--------------------
Optional export path. Requires:
    pip install gspread google-auth
And a service account JSON key (free, from Google Cloud Console) shared
with edit access to the target sheet. Set in .env:
    GOOGLE_SERVICE_ACCOUNT_JSON=path/to/key.json
    GOOGLE_SHEET_ID=your_sheet_id
"""

from datetime import datetime

from alip import config
from alip.ai.models import AviationLeadershipMove


def export(moves: list[AviationLeadershipMove]) -> None:
    if not config.GOOGLE_SERVICE_ACCOUNT_JSON or not config.GOOGLE_SHEET_ID:
        print("  [skip] Google Sheets export not configured — skipping.")
        return

    try:
        import gspread
        gc = gspread.service_account(filename=config.GOOGLE_SERVICE_ACCOUNT_JSON)
        sh = gc.open_by_key(config.GOOGLE_SHEET_ID).sheet1
        for m in moves:
            sh.append_row([
                datetime.now().isoformat(timespec="seconds"),
                m.executive_name, m.new_role, m.company, m.source_url, m.confidence,
            ])
        print("  [ok] Pushed results to Google Sheets.")
    except Exception as e:
        print(f"  [warn] Google Sheets export failed: {e}")
