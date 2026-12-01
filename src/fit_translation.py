#!/usr/bin/env python3
"""Per-statistic league translation coefficients, with shrinkage at two levels.

Level 1  a player's own gap between club and FIBA, weighted by her sample
Level 2  a league's coefficient, shrunk toward the global mean across leagues

Level 2 is the part that matters when a league sends three players. A raw mean
of three noisy gaps is not a coefficient; shrinking it toward the global mean in
proportion to its precision is the same idea used on the players, one level up.
This is a random-effects meta-analysis, and the estimator is the one Efron and
Morris demonstrated on group means.

Only efficiency is compared, never volume. A player's role changes between club
and national team, and counting production would absorb that as though it were
league quality.

Free throws are the placebo. Same rim, same distance, nobody guarding: the gap
should be near zero. If it is not, the model is measuring something other than
league difficulty and no other coefficient should be believed.
"""
import json, math, re, unicodedata
from datetime import date
from collections import Counter, defaultdict
import sys
from pathlib import Path

DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(DIR))
from paths import DATA as T  # noqa: E402
import leagues as L  # noqa: E402

# (label, made, attempted). Free throws first: it is the check, not a result.
SHOOTING = [('free throw', 'freeThrowsMade', 'freeThrowsAttempted'),
            ('two point',  'twoPtsMade',     'twoPtsAttempted'),
            ('three point','threePtsMade',   'threePtsAttempted')]

# Field goals are deliberately absent. On the club leaderboard endpoint the
# fgMade/fgAttempt fields are not field goals in the standard sense: for
# A'ja Wilson's 2025 season they read 950/1940 against a true 2PM+3PM of
# 459/931, roughly double. The giveaway is the points identity, which closes
# exactly on the explicit shot fields and not at all on the fg ones:
#     2*427 + 3*32 + 334 = 1284 = reported points
# while 950 made field goals plus 334 free throws could not produce 1284 points
# under any arithmetic. The FIBA boxscore endpoint's fg fields ARE standard --
# all 1,680 rows satisfy the identity -- so this is an endpoint difference, not
# a league one, and it only ever corrupted the club side.
#
# Two- and three-pointers are unaffected: both sides use the explicit, verified
# shot2/shot3 fields, and field goals added nothing those two did not already
# decompose.

# Counting statistics, as events per 40 minutes. These are rates over an
# exposure rather than proportions of attempts, so they need their own model:
# for a count N over t minutes the rate N/t has variance lambda/t, which gives
# a difference of two rates the variance lambda*(1/t_fiba + 1/t_club). That is
# the same shape as the proportion case and, importantly, the same discipline --
# the variance is evaluated at the pooled rate, so a weight depends on minutes
# played and never on how the sample happened to land.
#
# Volume is never compared, only rate. A player's role changes between club and
# national team and raw totals would absorb that as if it were league quality.
KIND = {}   # stat label -> 'shooting' | 'rate', set below

RATES = [('off rebounds', 'offReb'), ('def rebounds', 'defReb'),
         ('assists', 'assists'), ('steals', 'steals'),
         ('blocks', 'blocks'), ('turnovers', 'turnovers')]
PER = 40.0

# Shooting coefficients are proportions and are reported in percentage points,
# so they scale by 100. Rate coefficients are already events per 40 minutes and
# must not be scaled -- printing them through the percentage path rendered a
# gap of 0.87 rebounds as -87.1.
KIND.update({lab: 'shooting' for lab, _, _ in SHOOTING} if False else {})


def scale_of(label):
    return 100.0 if KIND.get(label) == 'shooting' else 1.0


def unit_of(label):
    return 'pts' if KIND.get(label) == 'shooting' else 'per40'

MIN_CLUB_MIN = 200      # club minutes before a rate means anything
MIN_FIBA_MIN = 40

MIN_CLUB_ATT = 40      # club sample needed before a player's gap means anything
MIN_FIBA_ATT = 8


KIND.update({lab: 'shooting' for lab, _, _ in SHOOTING})
KIND.update({lab: 'rate' for lab, _ in RATES})


def ca_club(c, att):
    return c[att]


def norm(n):
    """Normalised join key for a player name.

    Accents are folded to their base letter rather than deleted. Stripping
    non-ASCII outright maps "Dugalic" to dugalic but "Dugalic" with its acute
    accent to dugali, so the two spellings of one player never meet. FIBA
    records carry no diacritics while club records do, so every accented club
    name was failing to match in silence -- folding recovers seven of them.
    """
    s = unicodedata.normalize('NFKD', n or '')
    s = ''.join(c for c in s if not unicodedata.combining(c))
    return re.sub(r'[^a-z]', '', s.lower())


def pooled(rows, made, att):
    m = sum(r[made] for r in rows)
    a = sum(r[att] for r in rows)
    return (m / a if a else None), a


def shrink_groups(groups):
    """Random-effects pooling of per-league gaps.

    groups: {league: [(gap, variance), ...]}
    Returns {league: (shrunk gap, n, raw gap)}.

    tau2 is the spread of true league effects, estimated by DerSimonian-Laird.
    Where it is near zero the leagues are indistinguishable and everything
    collapses to the global mean, which is the correct answer rather than a
    failure: it says the data cannot tell the leagues apart.
    """
    flat = [(g, v) for lst in groups.values() for g, v in lst]
    if not flat:
        return {}
    # global mean, inverse-variance weighted
    W = sum(1 / v for _, v in flat if v > 0)
    mu = sum(g / v for g, v in flat if v > 0) / W

    # between-league variance
    means = {}
    for lg, lst in groups.items():
        w = sum(1 / v for _, v in lst if v > 0)
        if w <= 0:
            continue
        means[lg] = (sum(g / v for g, v in lst if v > 0) / w, 1 / w)
    if len(means) < 2:
        return {lg: (m, len(groups[lg]), m, 1.0, math.sqrt(v), math.sqrt(v))
                for lg, (m, v) in means.items()}

    Q = sum((m - mu) ** 2 / v for m, v in means.values())
    df = len(means) - 1
    c = sum(1 / v for _, v in means.values()) - \
        sum(1 / v ** 2 for _, v in means.values()) / sum(1 / v for _, v in means.values())
    tau2 = max(0.0, (Q - df) / c) if c > 0 else 0.0

    var_mu = 1 / W if W > 0 else 0.0
    out = {}
    for lg, (m, v) in means.items():
        w = tau2 / (tau2 + v) if (tau2 + v) > 0 else 0.0   # weight on own data
        # Standard error of the shrunk estimate. The shrunk value is a blend of
        # the league's own mean and the global mean, so its variance blends the
        # two as well. Treating them as independent slightly understates the
        # result and it ignores uncertainty in tau2 itself, so these intervals
        # are approximate -- but a shrunk point estimate with no interval at all
        # invites being read as precise, which is worse.
        se = math.sqrt(w * w * v + (1 - w) * (1 - w) * var_mu)
        out[lg] = (w * m + (1 - w) * mu, len(groups[lg]), m, w,
                   se, math.sqrt(v))
    return out


def competition_counts():
    """Players per senior competition, from the raw FIBA scrape.

    Recorded into the fit output so the dashboard can render the table without
    the raw file, which is gitignored because the data is licensed. A page that
    needs an untracked input cannot be rebuilt by CI or by anyone cloning the
    repo.
    """
    path = T / 'fiba_senior.json'
    if not path.exists():
        return []
    c = Counter(v['competition'] for v in json.load(open(path)).values())
    return [{'competition': k, 'players': n} for k, n in c.most_common()]


def load_pairs():
    """Join FIBA appearances to contemporaneous club seasons.

    Two changes from the Synergy version. Club data is wehoop, aggregated per
    season rather than summed across a career, and a club season is only paired
    with a FIBA appearance within PAIR_WINDOW_YEARS of it. Pooling a player's
    whole career against one tournament inflated the matched count from 260 to
    477 while measuring how she aged rather than how her league translates.

    Returns [(league, fiba_totals, club_totals), ...].
    """
    import pandas as pd

    fiba_raw = json.load(open(T / 'fiba_senior.json'))
    club = pd.read_parquet(T / 'club_seasons.parquet')
    club['k'] = club['name'].map(norm)

    # FIBA side: one line per player, pooling only the scoped competitions, and
    # keeping the years she appeared so club seasons can be matched to them.
    f_idx, f_years = defaultdict(lambda: defaultdict(float)), defaultdict(set)
    for v in fiba_raw.values():
        if not L.is_scoped(v.get('competition')):
            continue
        k = norm(v['name'])
        for f, val in v.items():
            if isinstance(val, (int, float)):
                f_idx[k][f] += val
        f_idx[k]['_name'] = v['name']
        f_idx[k]['_nation'] = v['nation']
        f_years[k].add(int(v['season']))

    pairs, leagues = [], []
    for lg, sub in club.groupby('league'):
        leagues.append(lg)
        by_player = {}
        for k, rows in sub.groupby('k'):
            if k not in f_idx:
                continue
            yrs = f_years[k]
            keep = rows[[any(abs(int(y) - fy) <= L.PAIR_WINDOW_YEARS
                             for fy in yrs) for y in rows.end_year]]
            if keep.empty:
                continue
            agg = defaultdict(float)
            for c in keep.columns:
                if c in ('league', 'season', 'name', 'team', 'position',
                         'headshot', 'k', 'athlete_id'):
                    continue
                try:
                    agg[c] = float(keep[c].sum())
                except (TypeError, ValueError):
                    pass
            last = keep.sort_values('end_year').iloc[-1]
            agg['_name'] = last['name']
            agg['_team'] = last['team']
            agg['_position'] = last['position']
            agg['_headshot'] = last['headshot']
            agg['_seasons'] = len(keep)
            by_player[k] = agg
        for k, agg in by_player.items():
            pairs.append((lg, f_idx[k], agg))

    return pairs, L.ordered(leagues)


def fit(pairs, leagues, min_club=MIN_CLUB_ATT, min_fiba=MIN_FIBA_ATT,
        verbose=True):
    """Fit every statistic at the given sample thresholds.

    Separated from main so the thresholds can be swept without re-reading or
    re-joining the data -- robustness.py relies on this.
    """
    clubs = {lg: None for lg in leagues}
    if verbose:
        print(f'matched players: {len(pairs)}')
        for lg in clubs:
            print(f'   {lg}: {sum(1 for p in pairs if p[0] == lg)}')

    if verbose:
        print(f"\n{'statistic':13} {'league':6} {'n':>4} {'club':>7} {'FIBA':>7} "
              f"{'raw gap':>8} {'shrunk':>8} {'own wt':>7}")
    keep, raws, cells, players, ses = {}, {}, [], [], {}
    for label, made, att in SHOOTING:
        groups = defaultdict(list)
        cell = {}
        subs = {}
        for lg in clubs:
            sub = [(f, c) for l, f, c in pairs if l == lg
                   and c[att] >= min_club and f[att] >= min_fiba]
            if len(sub) >= 3:
                subs[lg] = sub

        # One pooled rate for the whole statistic, used only to build the
        # weights. Using each player's OWN observed rate here is a trap: a
        # player who went 8/8 in FIBA has an observed rate of 1.0, so her
        # p(1-p) term is exactly zero, her variance collapses and her
        # inverse-variance weight explodes. Players at 0% do the same. The
        # extremes then dominate the mean in both directions, which is what
        # made free throws read +4.9 against a raw gap of -3.1.
        # Weights must depend on sample size, not on how the sample landed.
        all_rows = [r for sub in subs.values() for pair in sub for r in pair]
        pbar = pooled(all_rows, made, att)[0] or 0.5
        pq = pbar * (1 - pbar)

        for lg, sub in subs.items():
            for f, c in sub:
                cr, ca = f[made] / f[att], f[att]
                kr, ka = c[made] / c[att], c[att]
                gap = cr - kr
                players.append({'stat': label, 'kind': 'shooting',
                                'league': lg,
                                'name': c['_name'], 'fiba_name': f['_name'],
                                'team': c['_team'], 'nation': f['_nation'],
                                'position': c.get('_position'),
                                'headshot': c.get('_headshot'),
                                'club_made': c[made], 'club_att': ca_club(c, att),
                                'club_rate': kr, 'fiba_made': f[made],
                                'fiba_att': ca, 'fiba_rate': cr, 'gap': gap})
                # variance of a difference of two proportions, evaluated at the
                # common rate so the weight is a function of attempts alone
                var = pq * (1 / ca + 1 / ka)
                groups[lg].append((gap, max(var, 1e-9)))
            cell[lg] = (len(sub),
                        pooled([c for _, c in sub], made, att)[0],
                        pooled([f for f, _ in sub], made, att)[0])
        res = shrink_groups(groups)
        for lg in sorted(cell):
            n, cl, fb = cell[lg]
            r = res.get(lg)
            if not r:
                continue
            shrunk, _, raw = r[0], r[1], r[2]
            w = r[3] if len(r) > 3 else 1.0
            se_shrunk = r[4] if len(r) > 4 else 0.0
            se_raw = r[5] if len(r) > 5 else 0.0
            ses[(label, lg)] = (se_shrunk, se_raw)
            if verbose:
                print(f'{label:13} {lg:6} {n:4} {100*cl:6.1f}% {100*fb:6.1f}% '
                      f'{100*(fb-cl):+7.1f} {100*shrunk:+7.1f} {w:6.0%}')
            keep[(label, lg)] = shrunk
            raws[(label, lg)] = fb - cl
            cells.append({'stat': label, 'league': lg, 'n': n,
                          'club': cl, 'fiba': fb, 'raw_gap': fb - cl,
                          'shrunk': shrunk, 'own_weight': w,
                          'se_shrunk': se_shrunk, 'se_raw': se_raw,
                          'ci_lo': shrunk - 1.96 * se_shrunk,
                          'ci_hi': shrunk + 1.96 * se_shrunk,
                          'is_control': label == 'free throw'})

    # ---- what the placebo forces us to do -------------------------------
    #
    # The free-throw gap came out near -3 points in BOTH leagues. Nobody
    # guards a free throw, so that cannot be league difficulty. It is a
    # common cost of playing FIBA at all -- travel, unfamiliar teammates, a
    # different ball, less rest -- and it sits on every absolute gap alike.
    #
    # So the absolute gaps are not interpretable as league strength, but the
    # DIFFERENCE between two leagues is: the shared offset cancels. That is
    # the number the roster decision needs anyway, since it asks how an NCAA
    # season compares with a WNBA season, not how either compares with FIBA.
    # ---- rate statistics -------------------------------------------------
    for label, field in RATES:
        groups = defaultdict(list)
        subs, cell = {}, {}
        for lg in leagues:
            sub = [(f, c) for l, f, c in pairs if l == lg
                   and c.get('minutes', 0) >= MIN_CLUB_MIN
                   and (f.get('secondsPlayed', 0) / 60) >= MIN_FIBA_MIN]
            if len(sub) >= 3:
                subs[lg] = sub
        if not subs:
            continue
        # pooled rate for the whole statistic, used only to build the weights
        tot_e = sum(f[field] + c[field] for sb in subs.values() for f, c in sb)
        tot_t = sum(f['secondsPlayed'] / 60 + c['minutes']
                    for sb in subs.values() for f, c in sb)
        lam = (tot_e / tot_t) if tot_t else 0.01

        for lg, sub in subs.items():
            for f, c in sub:
                tf, tc = f['secondsPlayed'] / 60, c['minutes']
                rf, rc = f[field] / tf, c[field] / tc
                gap = (rf - rc) * PER
                var = max(lam * (1 / tf + 1 / tc) * PER * PER, 1e-9)
                groups[lg].append((gap, var))
                players.append({'stat': label, 'kind': 'rate', 'league': lg,
                                'name': c['_name'], 'fiba_name': f['_name'],
                                'team': c['_team'], 'nation': f['_nation'],
                                'position': c.get('_position'),
                                'headshot': c.get('_headshot'),
                                'club_rate': rc * PER, 'fiba_rate': rf * PER,
                                'club_att': tc, 'fiba_att': tf,
                                'club_made': c[field], 'fiba_made': f[field],
                                'gap': gap})
            ef = sum(f[field] for f, _ in sub)
            tfm = sum(f['secondsPlayed'] / 60 for f, _ in sub)
            ec = sum(c[field] for _, c in sub)
            tcm = sum(c['minutes'] for _, c in sub)
            cell[lg] = (len(sub), ec / tcm * PER, ef / tfm * PER)

        res = shrink_groups(groups)
        for lg in sorted(cell):
            n, cl, fb = cell[lg]
            r = res.get(lg)
            if not r:
                continue
            shrunk, raw, w = r[0], r[2], r[3] if len(r) > 3 else 1.0
            se_s = r[4] if len(r) > 4 else 0.0
            se_r = r[5] if len(r) > 5 else 0.0
            keep[(label, lg)] = shrunk
            raws[(label, lg)] = fb - cl
            ses[(label, lg)] = (se_s, se_r)
            cells.append({'stat': label, 'kind': 'rate', 'league': lg, 'n': n,
                          'club': cl, 'fiba': fb, 'raw_gap': fb - cl,
                          'shrunk': shrunk, 'own_weight': w,
                          'se_shrunk': se_s, 'se_raw': se_r,
                          'ci_lo': shrunk - 1.96 * se_s,
                          'ci_hi': shrunk + 1.96 * se_s,
                          'is_control': False})
            if verbose:
                print(f'{label:13} {lg:6} {n:4} {cl:6.2f}  {fb:6.2f}  '
                      f'{fb-cl:+7.2f} {shrunk:+7.2f} {w:6.0%}  per40')

    offset, diffs = 0.0, []

    # The control, averaged across every league present. With two leagues an
    # agreement could be coincidence; with three independent leagues agreeing it
    # is real evidence of a common environment offset -- and a league that
    # disagrees is evidence against the whole common-offset story, which makes
    # this a sharper test than it was with a pair.
    ctl = [keep[(L.CONTROL, lg)] for lg in leagues if (L.CONTROL, lg) in keep]
    if ctl:
        offset = sum(ctl) / len(ctl)
        if verbose:
            print(f"\nFIBA environment offset, from the {L.CONTROL} control "
                  f"across {len(ctl)} leagues: {100*offset:+.1f} pts")
            print('Absolute gaps carry this offset; league differences do not.\n')

    # Every pairwise difference, plus the reference-league view. A difference
    # cancels whatever the offset is, so it needs no adjustment and makes no
    # assumption about the control.
    if verbose and len(leagues) > 1:
        print(f"{'statistic':13} {'pair':24} {'diff(raw)':>10} {'95% CI':>18}")
    for label in [x[0] for x in SHOOTING] + [x[0] for x in RATES]:
        for i, a in enumerate(leagues):
            for b in leagues[i + 1:]:
                if (label, a) not in raws or (label, b) not in raws:
                    continue
                d = raws[(label, a)] - raws[(label, b)]
                sa, sb = ses[(label, a)][1], ses[(label, b)][1]
                se_d = math.sqrt(sa * sa + sb * sb)
                lo, hi = d - 1.96 * se_d, d + 1.96 * se_d
                sc = scale_of(label)
                diffs.append({
                    'stat': label, 'kind': KIND.get(label), 'scale': sc,
                    'a': a, 'b': b,
                    'pair': f'{L.label(a)} - {L.label(b)}',
                    'diff_raw': d,
                    'diff_shrunk': keep[(label, a)] - keep[(label, b)],
                    'se_diff': se_d, 'diff_ci_lo': lo, 'diff_ci_hi': hi,
                    'crosses_zero': lo <= 0 <= hi,
                    'vs_reference': L.REFERENCE in (a, b),
                    'is_control': label == L.CONTROL})
                if verbose:
                    tag = '  <- control' if label == L.CONTROL else ''
                    print(f'{label:13} {L.label(a)[:11]:12}- '
                          f'{L.label(b)[:11]:11} {sc*d:+9.2f} '
                          f'[{sc*lo:+6.2f},{sc*hi:+6.2f}] '
                          f'{unit_of(label):5}{tag}')

    # per-league adjusted values, for the leagues themselves rather than pairs
    adjusted = [{'stat': label, 'league': lg,
                 'adj': keep[(label, lg)] - offset,
                 'shrunk': keep[(label, lg)], 'raw': raws[(label, lg)]}
                for label in [x[0] for x in SHOOTING]
                for lg in leagues if (label, lg) in keep]

    # ---- position splits -------------------------------------------------
    # Pooled, not shrunk: the cells are too small to fit a second level over,
    # and they are reported as a breakdown rather than as coefficients.
    POS = ('G', 'F', 'C')
    by = defaultdict(list)
    for r in players:
        if r.get('position') in POS:
            by[(r['stat'], r['league'], r['position'])].append(r)
    position = []
    for (stat, lg, pos), rows in sorted(by.items()):
        if len(rows) < 6:
            continue
        cm = sum(r['club_made'] for r in rows)
        ca = sum(r['club_att'] for r in rows)
        fm = sum(r['fiba_made'] for r in rows)
        fa = sum(r['fiba_att'] for r in rows)
        if not ca or not fa:
            continue
        kind = rows[0].get('kind', 'shooting')
        mult = 1.0 if kind == 'shooting' else PER
        c, f = cm / ca * mult, fm / fa * mult
        position.append({'stat': stat, 'kind': kind, 'league': lg,
                         'position': pos, 'n': len(rows),
                         'club': c, 'fiba': f, 'gap': f - c})

    return {'fitted_on': date.today().isoformat(),
            'leagues': [{'key': k, 'label': L.label(k)} for k in leagues],
            'reference': L.REFERENCE, 'control': L.CONTROL,
            'adjusted': adjusted, 'position': position,
            'competitions': competition_counts(),
            'offset': offset, 'cells': cells, 'diffs': diffs,
            'players': players,
            'matched': {'total': len(pairs),
                        'by_league': {lg: sum(1 for p in pairs if p[0] == lg)
                                      for lg in leagues}},
            'min_club_att': min_club, 'min_fiba_att': min_fiba}


def main():
    pairs, leagues = load_pairs()
    res = fit(pairs, leagues)

    # Write results out so the dashboard is rendered from data rather than from
    # numbers retyped by hand. matched_pairs carries every player-level row that
    # backs a coefficient, because the club-to-FIBA join is on name rather than
    # id and needs to be auditable rather than trusted.
    T.mkdir(parents=True, exist_ok=True)
    players = res.pop('players')
    json.dump(res, open(T / 'coefficients.json', 'w'), indent=1)
    json.dump(players, open(T / 'matched_pairs.json', 'w'), indent=1)
    print(f"\nwrote coefficients.json ({len(res['cells'])} cells) and "
          f'matched_pairs.json ({len(players)} player-stat rows)')


if __name__ == '__main__':
    main()
