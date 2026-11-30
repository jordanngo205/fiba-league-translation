#!/usr/bin/env python3
"""Aggregate wehoop game rows into per-player, per-season club lines.

Kept separate from the fetch so the season grain is explicit. The old Synergy
pipeline summed every season a player had into one line, which was tolerable
across two seasons and is not across eleven: a freshman year and a senior year
are not the same player, and pooling them turns a league coefficient into a
development curve.

Each row is one player in one league in one season, with the calendar year the
season ENDS in, so it can be paired against a FIBA appearance by date.
"""
import sys
from pathlib import Path

import pandas as pd

DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(DIR))
from paths import DATA  # noqa: E402

SUM = ['twoPtsMade', 'twoPtsAttempted', 'threePtsMade', 'threePtsAttempted',
       'freeThrowsMade', 'freeThrowsAttempted', 'fieldGoalsMade',
       'fieldGoalsAttempted', 'points', 'offReb', 'defReb', 'rebounds',
       'assists', 'steals', 'blocks', 'turnovers', 'fouls', 'minutes']


def end_year(row):
    """Calendar year the season finishes in. NCAA 2024-25 -> 2025."""
    s = row['season']
    return int(s[:4]) + 1 if '-' in s else int(s)


def main():
    src = DATA / 'club_games.parquet'
    if not src.exists():
        sys.exit('run fetch_wehoop.py first')
    d = pd.read_parquet(src)

    d['end_year'] = d.apply(end_year, axis=1)
    g = d.groupby(['athlete_id', 'league', 'season', 'end_year'], as_index=False)
    out = g.agg(**{c: (c, 'sum') for c in SUM},
                gp=('game_id', 'nunique'),
                name=('athlete_display_name', 'last'),
                team=('team_name', 'last'),
                position=('athlete_position_abbreviation', 'last'),
                headshot=('athlete_headshot_href', 'last'))

    print(f'{len(out):,} player-seasons')
    for lg, sub in out.groupby('league'):
        print(f'   {lg}: {len(sub):>6,} player-seasons, '
              f'{sub.athlete_id.nunique():>5} players, '
              f'{sub.end_year.min()}-{sub.end_year.max()}')
    print(f'   position present on {out.position.notna().mean():.0%} of rows')

    dest = DATA / 'club_seasons.parquet'
    out.to_parquet(dest, index=False)
    print(f'\nwrote {dest.name}')


if __name__ == '__main__':
    main()
