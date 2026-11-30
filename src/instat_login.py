#!/usr/bin/env python3
"""Open the InStat Chrome profile and wait for a human to sign in.

Deliberately does nothing but wait. The password is typed by the person, into
Hudl's own page, in a window they can see; this script only confirms the result
and leaves the session in the profile so later runs need no sign-in.
"""
import sys
import time
from pathlib import Path

DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(DIR))
from paths import ROOT  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

BASE = 'https://app.hudl.com/instat/basketball'
PROFILE = ROOT / 'data' / 'instat' / 'profile'
WAIT_MINUTES = 10


def signed_in(page):
    return ('/instat/basketball' in page.url
            and not page.locator('input[type=password]').count())


def main():
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(PROFILE), channel='chrome', headless=False,
            viewport={'width': 1500, 'height': 950})
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(BASE)
        print(f'Chrome is open. Sign in to Hudl in that window.', flush=True)
        print(f'Waiting up to {WAIT_MINUTES} min...', flush=True)

        deadline = time.time() + WAIT_MINUTES * 60
        while time.time() < deadline:
            try:
                if signed_in(page):
                    time.sleep(4)          # let the app settle
                    print(f'SIGNED IN — {page.url}', flush=True)
                    print('Session saved to the profile. '
                          'Closing in 3s.', flush=True)
                    time.sleep(3)
                    ctx.close()
                    return 0
            except Exception:
                pass
            time.sleep(3)

        print('Timed out waiting for sign-in.', flush=True)
        ctx.close()
        return 1


if __name__ == '__main__':
    sys.exit(main())
