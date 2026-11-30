#!/usr/bin/env python3
"""NCAA and WNBA box scores from SportsDataverse (wehoop) release parquets.

Replaces the Synergy club scrapers. Three reasons this is strictly better for
this project:

  * no authentication, so no sessions to rotate and no account to lock
  * per-GAME rows rather than season aggregates, so a season can be split,
    re-weighted or validated out of sample
  * counting stats and position, neither of which the Synergy leaderboard
    endpoint returned -- position is what the 2/3 roster question turns on

The files are plain GitHub release assets, public and versioned. ESPN season
numbering labels a college season by its finishing year, so 2026 is 2025-26.
"""
import sys
from pathlib import Path

import pandas as pd
import requests

DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(DIR))
from paths import DATA  # noqa: E402

REL = ('https://github.com/sportsdataverse/sportsdataverse-data/'
       'releases/download')
RAW = DATA / 'raw'

# ESPN labels a college season by the year it ends in: 2025 is 2024-25.
#
# The range is wide on purpose. Sample size is the binding constraint on every
# coefficient here -- the three-point difference fails to clear zero mainly
# because its cells hold fifty-odd players -- and the cheapest way to grow it is
# more seasons, not more leagues. A player who appeared at a 2025 FIBA event may
# have four club seasons behind her, which both adds matched players and tightens
# each one's club estimate.
FIRST_SEASON, LAST_SEASON = 2016, 2026
SOURCES = ([('ncaa', y, 'espn_womens_college_basketball')
            for y in range(FIRST_SEASON, LAST_SEASON + 1)]
           + [('wnba', y, 'espn_wnba')
              for y in range(FIRST_SEASON, LAST_SEASON + 1)])

# Columns the fit needs, mapped to the names it already uses.
RENAME = {
    'field_goals_made': 'fieldGoalsMade',
    'field_goals_attempted': 'fieldGoalsAttempted',
    'three_point_field_goals_made': 'threePtsMade',
    'three_point_field_goals_attempted': 'threePtsAttempted',
    'free_throws_made': 'freeThrowsMade',
    'free_throws_attempted': 'freeThrowsAttempted',
    'offensive_rebounds': 'offReb', 'defensive_rebounds': 'defReb',
    'rebounds': 'rebounds', 'assists': 'assists', 'steals': 'steals',
    'blocks': 'blocks', 'turnovers': 'turnovers', 'fouls': 'fouls',
    'points': 'points',
}
NUMERIC = list(RENAME.values()) + ['twoPtsMade', 'twoPtsAttempted', 'minutes']


def season_label(league, season):
    return f'{season - 1}-{str(season)[2:]}' if league == 'ncaa' else str(season)


def fetch(offline=False):
    RAW.mkdir(parents=True, exist_ok=True)
    for league, season, tag in SOURCES:
        dest = RAW / f'{league}_player_box_{season}.parquet'
        if offline and dest.exists():
            print(f'  {dest.name}: cached')
            continue
        url = f'{REL}/{tag}_player_boxscores/player_box_{season}.parquet'
        r = requests.get(url, timeout=180)
        r.raise_for_status()
        dest.write_bytes(r.content)
        print(f'  {dest.name}: {len(r.content) / 1e6:.1f} MB')


def load_games():
    """Every player-game row, tidied and with two-pointers derived."""
    frames = []
    for league, season, _ in SOURCES:
        path = RAW / f'{league}_player_box_{season}.parquet'
        if not path.exists():
            print(f'  missing {path.name}, run without --offline')
            continue
        d = pd.read_parquet(path)
        # A listed-but-unused player carries a row of zeros. Counting those as
        # appearances is the defect that once put a player at 29 games when she
        # had played 8.
        #
        # The 'active' column cannot be used for this. It is inconsistent
        # between files: in the 2024-25 college release it is boolean and False
        # on all 164,618 rows, which would mean nobody played all season, while
        # the 2025-26 release has it as an object column with a mix of True,
        # False and None. Filtering on it silently discarded an entire season.
        #
        # did_not_play is consistently boolean, and minutes played is the
        # physical test: a player who was on the floor has time on the clock.
        if 'did_not_play' in d:
            d = d[d['did_not_play'] != True]          # noqa: E712
        d = d.rename(columns=RENAME)
        d['minutes'] = pd.to_numeric(d.get('minutes'), errors='coerce').fillna(0)
        d = d[d['minutes'] > 0]
        for c in RENAME.values():
            d[c] = pd.to_numeric(d.get(c), errors='coerce').fillna(0)
        # ESPN reports field goals as the total; two-pointers are the remainder.
        d['twoPtsMade'] = d['fieldGoalsMade'] - d['threePtsMade']
        d['twoPtsAttempted'] = d['fieldGoalsAttempted'] - d['threePtsAttempted']
        d['league'] = league
        d['season'] = season_label(league, season)
        frames.append(d)
    if not frames:
        sys.exit('no parquet files found')
    return pd.concat(frames, ignore_index=True)


def drop_corrupt(d):
    """Remove rows that cannot be internally true.

    Across eleven seasons ESPN carries a handful of mistyped box scores: rows
    whose shooting splits do not reconstruct the points, and a couple where
    three-point attempts exceed field-goal attempts, implying negative
    two-pointers. They are a twentieth of a percent of the data and there is no
    way to know which field is wrong, so they are dropped rather than repaired
    or silently averaged in.
    """
    implied = 2 * d['twoPtsMade'] + 3 * d['threePtsMade'] + d['freeThrowsMade']
    ok = ((implied - d['points']).abs() <= 0.5) & (d['twoPtsAttempted'] >= 0) \
        & (d['twoPtsMade'] >= 0)
    n = (~ok).sum()
    if n:
        print(f'  dropped {n} internally inconsistent rows '
              f'({n / len(d):.4%})')
    return d[ok].copy()


def check(d):
    """The points identity, which is how the Synergy field-goal defect was
    caught. Two-pointers are derived here, so it is worth re-proving."""
    implied = 2 * d['twoPtsMade'] + 3 * d['threePtsMade'] + d['freeThrowsMade']
    bad = (implied - d['points']).abs() > 0.5
    print(f'  points identity: {len(d) - bad.sum():,} of {len(d):,} rows agree'
          f'  ({bad.sum()} mismatched)')
    neg = (d['twoPtsAttempted'] < 0).sum()
    if neg:
        print(f'  WARNING: {neg} rows with negative two-point attempts')
    return bad.sum() == 0


def main():
    offline = '--offline' in sys.argv
    print('fetching wehoop release parquets')
    fetch(offline)
    d = load_games()
    print(f'\n{len(d):,} player-game rows')
    for (lg, sn), g in d.groupby(['league', 'season']):
        print(f'   {lg:5} {sn:9} {len(g):>7,} rows  '
              f'{g.athlete_id.nunique():>5} players  '
              f'{g.game_id.nunique():>4} games')
    d = drop_corrupt(d)
    check(d)
    out = DATA / 'club_games.parquet'
    d.to_parquet(out, index=False)
    print(f'\nwrote {out.name}  ({out.stat().st_size / 1e6:.1f} MB)')


if __name__ == '__main__':
    main()
