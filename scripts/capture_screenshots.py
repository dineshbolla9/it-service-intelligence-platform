"""Capture screenshots of the running dashboard for the README.

Usage:
    streamlit run dashboard/app.py          # in another terminal
    playwright install chromium             # once
    python scripts/capture_screenshots.py [--url http://localhost:8501]
"""

from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"
TABS = [
    ("Executive overview", "01_executive_overview.png"),
    ("SLA performance", "02_sla_performance.png"),
    ("Resolution", "03_resolution.png"),
    ("Backlog", "04_backlog.png"),
    ("Priority & category", "05_priority_category.png"),
    ("Teams", "06_teams.png"),
    ("Pipeline & data quality", "07_pipeline.png"),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8501")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1000}, device_scale_factor=1.5)
        page.goto(args.url, wait_until="networkidle")
        page.get_by_text("IT Service Intelligence", exact=True).first.wait_for(timeout=60_000)
        for label, filename in TABS:
            page.get_by_role("tab", name=label).click()
            page.wait_for_timeout(2500)
            page.screenshot(path=str(OUT / filename), full_page=False)
            print("saved", OUT / filename)
        browser.close()


if __name__ == "__main__":
    main()
