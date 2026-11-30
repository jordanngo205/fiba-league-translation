#!/usr/bin/env python3
"""Browse InStat by competition.

Established by exploration: InStat's search has three tabs -- Players, Teams and
Competitions -- and the Competitions tab lists FIBA national-team events
(Women's AmeriCup, the Olympic Pre-Qualifying tournaments, and so on) alongside
club leagues. That matters because it means the FIBA side can be enumerated by
competition rather than one player at a time, which is what makes InStat a
viable replacement for Synergy here rather than just a lookup tool.

Read-only and deliberately slow. It reuses a Chrome profile that is already
signed in and never types a password; if the session has lapsed it says so and
stops rather than attempting to sign in.
"""
import json
import sys
import time
from pathlib import Path

DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(DIR))
from paths import ROOT  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

BASE = 'https://app.hudl.com/instat/basketball'
PROFILE = ROOT / 'data' / 'instat' / 'profile'
OUT = ROOT / 'data' / 'instat'
PAUSE = 5.0
TABS = ('Players', 'Teams', 'Competitions')


def signed_in(page):
    """Any open tab on an InStat page with no password field.

    Checking only the tab we opened was too narrow: Hudl's universal login can
    establish the session in a different tab and leave the original showing a
    stale URL.
    """
    try:
        for pg in page.context.pages:
            if ('identity.hudl.com' not in pg.url and 'instat' in pg.url
                    and not pg.locator('input[type=password]').count()):
                return True
    except Exception:
        pass
    return False


def search(page, term, tab='Competitions'):
    """Type a term and read the named results tab."""
    page.goto(BASE)
    time.sleep(PAUSE)
    if not signed_in(page):
        sys.exit('Not signed in. Run `python3 src/instat_login.py`, sign in '
                 'by hand, then rerun.')
    box = page.locator('input').first
    box.click()
    box.type(term, delay=70)          # typed, not filled: the app debounces
    time.sleep(PAUSE)
    if tab in TABS:
        page.get_by_text(tab, exact=True).first.click()
        time.sleep(PAUSE)
    return page.inner_text('body')


def main():
    term = sys.argv[1] if len(sys.argv) > 1 else 'FIBA'
    tab = sys.argv[2] if len(sys.argv) > 2 else 'Competitions'
    captures = []
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(PROFILE), channel='chrome', headless=False,
            viewport={'width': 1500, 'height': 950})
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.on('response', lambda r: captures.append(r)
                if 'instatscout.com/data' in r.url else None)
        text = search(page, term, tab)
        print(text[:2500])
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / 'last_search.txt').write_text(text)
        ctx.close()


if __name__ == '__main__':
    main()
