"""
exporters/slack.py
-------------------
Pushes the final results list to a Slack channel via webhook. Needs only
SLACK_WEBHOOK_URL in .env — no OAuth, no service account.
"""

from datetime import datetime

import requests

from alip import config
from alip.ai.models import AviationLeadershipMove


def export(moves: list[AviationLeadershipMove]) -> None:
    if not config.SLACK_WEBHOOK_URL:
        print("  [skip] SLACK_WEBHOOK_URL not set in .env — skipping Slack export.")
        return
    if not moves:
        return

    lines = [f"*ALIP Leadership Radar — {datetime.now().strftime('%Y-%m-%d %H:%M')}*"]
    for i, m in enumerate(moves, 1):
        lines.append(
            f"{i}. *{m.executive_name}* -> {m.new_role} at *{m.company}* "
            f"(_{m.confidence} confidence_)\n   <{m.source_url}>"
        )
        if getattr(m, "summary", None):
            lines.append(f"   {m.summary}")

    payload = {"text": "\n".join(lines)}
    try:
        resp = requests.post(config.SLACK_WEBHOOK_URL, json=payload, timeout=10)
        resp.raise_for_status()
        print("  [ok] Pushed results to Slack.")
    except requests.RequestException as e:
        print(f"  [warn] Slack export failed: {e}")
