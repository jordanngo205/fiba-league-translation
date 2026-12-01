#!/usr/bin/env python3
"""Render docs/index.html from the fitted coefficients.

Every number on the page comes out of data/translation/*.json. Nothing is typed
in by hand, so the page cannot drift from the fit that produced it.

Charts are inline SVG with no external dependencies: the page is served from
GitHub Pages and should not need a CDN to render a coefficient plot.
"""
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(DIR))
from paths import DATA, DOCS  # noqa: E402
import leagues as L  # noqa: E402

LEAGUE = L.LEAGUES
SHOOTING = ['free throw', 'two point', 'three point']
RATES = ['off rebounds', 'def rebounds', 'assists', 'steals', 'blocks',
         'turnovers']
ORDER = SHOOTING + RATES

# Shooting coefficients are percentage points, rates are events per 40 minutes.
# They never share an axis: a chart with two scales on one axis is unreadable,
# so each family gets its own plot and its own unit label.
UNIT = {'shooting': 'pts', 'rate': 'per 40 min'}


def fmt(v, kind, sign=True):
    s = f'{v:+.2f}' if sign else f'{v:.2f}'
    return s if kind == 'rate' else (f'{v:+.1f}' if sign else f'{v:.1f}')


def esc(t):
    return (str(t).replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;'))


# --------------------------------------------------------------------------
# coefficient plot: estimate with a 95% interval, against a zero reference
# --------------------------------------------------------------------------
def forest(rows, width=720, row_h=42, pad_l=136, pad_r=56, dom=None,
           dec=1, unit=''):
    """Horizontal dot-and-interval plot. One row per entry.

    Values arrive in DISPLAY units -- percentage points for shooting, events
    per 40 minutes for rates -- and are plotted as given. An earlier version
    multiplied by 100 inside here, which double-scaled every value once the
    caller started converting units of its own and rendered -2.7 as -272.3.

    rows: [{label, sub, value, lo, hi, league, hollow, note}]
    A hollow marker means the interval covers zero -- shape, not colour alone,
    carries that distinction, and each row is also labelled in text.
    """
    if not rows:
        return ''
    lo = min(r['lo'] for r in rows)
    hi = max(r['hi'] for r in rows)
    if dom:
        lo, hi = min(lo, dom[0]), max(hi, dom[1])
    span = (hi - lo) or 1
    lo -= span * 0.12
    hi += span * 0.12
    h = len(rows) * row_h + 46
    iw = width - pad_l - pad_r

    def x(v):
        return pad_l + (v - lo) / (hi - lo) * iw

    # about six ticks, on round numbers in whatever unit the caller is using
    span_u = hi - lo
    raw_step = span_u / 6 or 1
    mag = 10 ** math.floor(math.log10(abs(raw_step)))
    step = next((m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw_step),
                10 * mag)
    first = math.ceil(lo / step) * step
    ticks, t = [], first
    while t <= hi and len(ticks) < 12:
        ticks.append(t)
        t += step

    o = [f'<svg class="chart" viewBox="0 0 {width} {h}" role="img" '
         f'aria-label="Coefficient estimates with 95 percent intervals">']
    # gridlines and tick labels
    for t in ticks:
        o.append(f'<line class="grid" x1="{x(t):.1f}" y1="28" '
                 f'x2="{x(t):.1f}" y2="{h - 18}"/>')
        o.append(f'<text class="tick" x="{x(t):.1f}" y="{h - 4}" '
                 f'text-anchor="middle">{t:+.{dec}f}</text>')
    # the zero reference is the thing every estimate is read against
    o.append(f'<line class="zero" x1="{x(0):.1f}" y1="22" '
             f'x2="{x(0):.1f}" y2="{h - 18}"/>')
    o.append(f'<text class="zero-lab" x="{x(0):.1f}" y="14" '
             f'text-anchor="middle">no change</text>')

    for i, r in enumerate(rows):
        cy = 40 + i * row_h
        col = f"var(--s-{r['league']})" if r.get('league') else 'var(--ink-2)'
        o.append(f'<text class="row-lab" x="{pad_l - 12}" y="{cy + 4}" '
                 f'text-anchor="end">{esc(r["label"])}</text>')
        if r.get('sub'):
            o.append(f'<text class="row-sub" x="{pad_l - 12}" y="{cy + 17}" '
                     f'text-anchor="end">{esc(r["sub"])}</text>')
        # interval, then a 2px surface ring under the marker so the two marks
        # stay legible where they overlap
        o.append(f'<line class="ci" x1="{x(r["lo"]):.1f}" y1="{cy}" '
                 f'x2="{x(r["hi"]):.1f}" y2="{cy}" stroke="{col}"/>')
        for e in (r['lo'], r['hi']):
            o.append(f'<line class="cap" x1="{x(e):.1f}" y1="{cy - 5}" '
                     f'x2="{x(e):.1f}" y2="{cy + 5}" stroke="{col}"/>')
        fill = 'var(--surface)' if r.get('hollow') else col
        o.append(f'<circle class="dot" cx="{x(r["value"]):.1f}" cy="{cy}" r="6.5" '
                 f'fill="{fill}" stroke="{col}"/>')
        # A point with no interval must not print one; lo == hi means the row
        # is a single pooled figure, not a fitted estimate.
        if abs(r['hi'] - r['lo']) < 1e-12:
            val = f'{r["value"]:+.{dec}f}'
        else:
            val = (f'{r["value"]:+.{dec}f}  [{r["lo"]:+.{dec}f}, '
                   f'{r["hi"]:+.{dec}f}]')
        o.append(f'<text class="row-val" x="{width - pad_r + 8}" y="{cy + 4}">'
                 f'{esc(val)}</text>')
        # invisible hit strip, comfortably larger than the marks
        tip = f'{r["label"]} — {val} {unit}' + (
            f' · {r["note"]}' if r.get('note') else '')
        o.append(f'<rect class="hit" x="{pad_l}" y="{cy - 16}" width="{iw}" '
                 f'height="32" data-tip="{esc(tip)}"/>')
    o.append('</svg>')
    return '\n'.join(o)


# --------------------------------------------------------------------------
# player scatter: club rate against FIBA rate, with the line of no change
# --------------------------------------------------------------------------
def scatter(pts, size=660, pad=58, kind='shooting', n_faces=22):
    """Club rate against FIBA rate, one player per point, drawn as her face.

    A headshot is a better mark than a dot: the reader recognises players, and
    the diagonal does the explaining -- above the line she was better in FIBA,
    below it worse.

    Only the biggest movers get a face. Drawing all 128 produced a solid mat of
    overlapping heads in which nothing was legible; the rest are plain dots, so
    the distribution is still complete while the faces stay readable.
    """
    if not pts:
        return ''
    iw = size - pad * 2
    mult = 100.0 if kind == 'shooting' else 1.0
    vals = [p['club_rate'] * mult for p in pts] + \
           [p['fiba_rate'] * mult for p in pts]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    lo, hi = max(0, lo - span * 0.12), hi + span * 0.12
    dec = 0 if kind == 'shooting' else 1
    unit = '%' if kind == 'shooting' else ''

    def px(v):
        return pad + (v - lo) / (hi - lo) * iw

    def py(v):
        return size - pad - (v - lo) / (hi - lo) * iw

    ticks = [lo + (hi - lo) * i / 4 for i in range(5)]
    o = [f'<svg class="chart scat" viewBox="0 0 {size} {size}" role="img" '
         f'aria-label="Club rate against FIBA rate, one face per player">',
         '<defs>']
    for i, p_ in enumerate(pts):
        o.append(f'<clipPath id="cp{i}"><circle cx="0" cy="0" r="13"/></clipPath>')
    o.append('</defs>')
    for t in ticks:
        o.append(f'<line class="grid" x1="{px(t):.1f}" y1="{py(lo):.1f}" '
                 f'x2="{px(t):.1f}" y2="{py(hi):.1f}"/>')
        o.append(f'<line class="grid" x1="{px(lo):.1f}" y1="{py(t):.1f}" '
                 f'x2="{px(hi):.1f}" y2="{py(t):.1f}"/>')
        o.append(f'<text class="tick" x="{px(t):.1f}" y="{size-pad+18}" '
                 f'text-anchor="middle">{t:.{dec}f}</text>')
        o.append(f'<text class="tick" x="{pad-9}" y="{py(t)+4:.1f}" '
                 f'text-anchor="end">{t:.{dec}f}</text>')
    o.append(f'<line class="ident" x1="{px(lo):.1f}" y1="{py(lo):.1f}" '
             f'x2="{px(hi):.1f}" y2="{py(hi):.1f}"/>')
    o.append(f'<text class="ident-lab" x="{px(lo+(hi-lo)*0.60):.1f}" '
             f'y="{py(lo+(hi-lo)*0.68):.1f}">same in both</text>')
    o.append(f'<text class="zone-lab" x="{pad+12}" y="{pad+16}">'
             f'better at FIBA</text>')
    o.append(f'<text class="zone-lab" x="{size-pad-12}" y="{size-pad-12}" '
             f'text-anchor="end">worse at FIBA</text>')

    # the biggest movers get a face; everyone else a dot
    faced = {id(q) for q in sorted(pts, key=lambda r: -abs(r['gap']))[:n_faces]}
    for i, p_ in enumerate(sorted(pts, key=lambda r: abs(r['gap']))):
        X, Y = px(p_['club_rate'] * mult), py(p_['fiba_rate'] * mult)
        col = f"var(--s-{p_['league']})"
        detail = (f'{p_["club_made"]:.0f}/{p_["club_att"]:.0f}'
                  if kind == 'shooting'
                  else f'{p_["club_made"]:.0f} in {p_["club_att"]:.0f} min')
        tip = (f'{p_["name"]} ({L.label(p_["league"])}) — '
               f'{p_["club_rate"]*mult:.{dec}f}{unit} club, '
               f'{p_["fiba_rate"]*mult:.{dec}f}{unit} FIBA · {detail}')
        o.append(f'<g transform="translate({X:.1f},{Y:.1f})" '
                 f'data-tip="{esc(tip)}">')
        if id(p_) in faced and p_.get('headshot'):
            o.append(f'<circle r="14.5" fill="var(--surface)"/>')
            o.append(f'<image href="{esc(p_["headshot"])}" x="-15" y="-17" '
                     f'width="30" height="30" clip-path="url(#cp{i})" '
                     f'preserveAspectRatio="xMidYMin slice"/>')
            o.append(f'<circle r="13" fill="none" stroke="{col}" '
                     f'stroke-width="2.5"/>')
        else:
            o.append(f'<circle r="6" fill="{col}" opacity=".75" '
                     f'stroke="var(--surface)" stroke-width="1.5"/>')
        o.append('</g>')

    o.append(f'<text class="ax" x="{pad+iw/2}" y="{size-8}" '
             f'text-anchor="middle">club{" rate (%)" if kind=="shooting" else " per 40"}</text>')
    o.append(f'<text class="ax" transform="translate(16,{pad+iw/2}) rotate(-90)" '
             f'text-anchor="middle">FIBA{" rate (%)" if kind=="shooting" else " per 40"}</text>')
    o.append('</svg>')
    return '\n'.join(o)


# --------------------------------------------------------------------------
# distribution of player gaps -- the coefficient is the centre of this cloud
# --------------------------------------------------------------------------
def histogram(rows, keys, width=720, height=190, lo=-0.40, hi=0.40, bins=20):
    """Stacked-by-league histogram of per-player gaps, with the mean marked."""
    if not rows:
        return ''
    pad_l, pad_b, pad_t = 44, 26, 16
    iw, ih = width - pad_l - 16, height - pad_b - pad_t
    step = (hi - lo) / bins
    counts = {k: [0] * bins for k in keys}
    for r in rows:
        b = int((max(lo, min(hi - 1e-9, r['gap'])) - lo) / step)
        if r['league'] in counts:
            counts[r['league']][b] += 1
    peak = max((sum(counts[k][i] for k in keys) for i in range(bins)), default=1) or 1

    o = [f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" '
         f'aria-label="Distribution of player gaps">']
    for t in range(-40, 41, 20):
        x = pad_l + ((t / 100) - lo) / (hi - lo) * iw
        o.append(f'<line class="grid" x1="{x:.1f}" y1="{pad_t}" x2="{x:.1f}" '
                 f'y2="{pad_t + ih}"/>')
        o.append(f'<text class="tick" x="{x:.1f}" y="{height - 8}" '
                 f'text-anchor="middle">{t:+d}</text>')
    xz = pad_l + (0 - lo) / (hi - lo) * iw
    o.append(f'<line class="zero" x1="{xz:.1f}" y1="{pad_t - 6}" x2="{xz:.1f}" '
             f'y2="{pad_t + ih}"/>')

    bw = iw / bins
    for i in range(bins):
        y = pad_t + ih
        for k in keys:
            n = counts[k][i]
            if not n:
                continue
            h = n / peak * ih
            # 2px gap between adjacent bars keeps the fills legible
            o.append(f'<rect x="{pad_l + i * bw + 1:.1f}" y="{y - h:.1f}" '
                     f'width="{bw - 2:.1f}" height="{h:.1f}" rx="2" '
                     f'fill="var(--s-{k})" data-tip="{esc(L.label(k))}: {n} '
                     f'players, gap {100*(lo+i*step):+.0f} to '
                     f'{100*(lo+(i+1)*step):+.0f}"/>')
            y -= h
    # each league's mean, as a tick above the axis
    for k in keys:
        g = [r['gap'] for r in rows if r['league'] == k]
        if not g:
            continue
        m = sum(g) / len(g)
        x = pad_l + (m - lo) / (hi - lo) * iw
        o.append(f'<line x1="{x:.1f}" y1="{pad_t - 6}" x2="{x:.1f}" '
                 f'y2="{pad_t + ih}" stroke="var(--s-{k})" stroke-width="2" '
                 f'stroke-dasharray="3 3"/>')
        o.append(f'<text class="tick" x="{x:.1f}" y="{pad_t - 8}" '
                 f'text-anchor="middle" fill="var(--s-{k})">'
                 f'{L.label(k)[:4]} avg</text>')
    o.append(f'<text class="ax" x="{pad_l + iw/2:.0f}" y="{height - 0}" '
             f'text-anchor="middle">gap, FIBA minus club (pts)</text>')
    o.append('</svg>')
    return '\n'.join(o)


# --------------------------------------------------------------------------
# who translated best and worst -- the leaderboard view
# --------------------------------------------------------------------------
def leaderboard(rows, n=10, kind='shooting'):
    """Biggest risers and fallers, as diverging bars from a shared centre.

    Unit-aware. An earlier version multiplied every gap by 100, which is right
    for a percentage and absurd for a rate: 0.86 rebounds per 40 rendered as
    +465, and a tooltip read "club 91/978 = 372%" where 91 was rebounds and 978
    was minutes.
    """
    if not rows:
        return ''
    mult = 100.0 if kind == 'shooting' else 1.0
    dec = 0 if kind == 'shooting' else 2
    unit = '%' if kind == 'shooting' else ''
    ranked = sorted(rows, key=lambda r: r['gap'])
    worst, best = ranked[:n], ranked[-n:][::-1]

    def block(items, title):
        mx = max((abs(r['gap']) for r in rows), default=1e-6) or 1e-6
        out = [f'<div class="lb"><h4>{esc(title)}</h4>']
        for r in items:
            w = abs(r['gap']) / mx * 100
            detail = (f'club {r["club_made"]:.0f}/{r["club_att"]:.0f}'
                      if kind == 'shooting'
                      else f'club {r["club_made"]:.0f} in '
                           f'{r["club_att"]:.0f} min')
            detail2 = (f'FIBA {r["fiba_made"]:.0f}/{r["fiba_att"]:.0f}'
                       if kind == 'shooting'
                       else f'FIBA {r["fiba_made"]:.0f} in '
                            f'{r["fiba_att"]:.0f} min')
            out.append(
                f'<div class="lb-row" data-tip="{detail} = '
                f'{r["club_rate"]*mult:.{dec}f}{unit} &rarr; {detail2} = '
                f'{r["fiba_rate"]*mult:.{dec}f}{unit}">'
                f'<span class="lb-nm">{esc(r["name"])}</span>'
                f'<span class="pill" style="background:var(--s-{r["league"]})">'
                f'{esc(L.label(r["league"]))}</span>'
                f'<span class="lb-bar"><i style="width:{w:.0f}%;'
                f'background:var(--s-{r["league"]})"></i></span>'
                f'<span class="lb-val">{r["gap"]*mult:+.{dec}f}</span></div>')
        return ''.join(out) + '</div>'

    return (f'<div class="lb-wrap">{block(best, "Translated best")}'
            f'{block(worst, "Translated worst")}</div>')


# --------------------------------------------------------------------------
# position split: grouped bars, one group per position
# --------------------------------------------------------------------------
def position_bars(rows, keys, width=720, kind='shooting'):
    """Club-to-FIBA gap by position, grouped by league.

    Pooled rather than shrunk and drawn without intervals, because these cells
    hold as few as eight players. They are a breakdown, not a second set of
    coefficients, and the note under the chart says so.
    """
    if not rows:
        return ''
    POS = ['G', 'F', 'C']
    # Only combinations that exist, so a league with nobody at a position does
    # not leave a blank row where a bar should be.
    present = [(pos, lg) for pos in POS for lg in keys
               if any(q['position'] == pos and q['league'] == lg for q in rows)]
    if not present:
        return ''
    dec = 1 if kind == 'shooting' else 2
    mult = 100.0 if kind == 'shooting' else 1.0
    vals = [r['gap'] * mult for r in rows]
    lim = max(1e-6, max(abs(min(vals)), abs(max(vals)))) * 1.25
    pad_l, pad_t, pad_b, gh = 54, 22, 34, 44
    h = pad_t + len(present) * gh + pad_b
    iw = width - pad_l - 70

    def x(v):
        return pad_l + (v + lim) / (2 * lim) * iw

    o = [f'<svg class="chart" viewBox="0 0 {width} {h}" role="img" '
         f'aria-label="Club to FIBA gap by position">']
    for t in (-lim, -lim / 2, 0, lim / 2, lim):
        o.append(f'<line class="grid" x1="{x(t):.1f}" y1="{pad_t - 6}" '
                 f'x2="{x(t):.1f}" y2="{h - pad_b + 6}"/>')
        o.append(f'<text class="tick" x="{x(t):.1f}" y="{h - pad_b + 22}" '
                 f'text-anchor="middle">{t:+.{dec}f}</text>')
    o.append(f'<line class="zero" x1="{x(0):.1f}" y1="{pad_t - 10}" '
             f'x2="{x(0):.1f}" y2="{h - pad_b + 6}"/>')

    for i, (pos, lg) in enumerate(present):
        r = next(q for q in rows
                 if q['position'] == pos and q['league'] == lg)
        cy = pad_t + i * gh + gh / 2
        v = r['gap'] * mult
        x0, x1 = (x(0), x(v)) if v >= 0 else (x(v), x(0))
        o.append(f'<text class="row-lab" x="{pad_l - 10}" y="{cy + 2}" '
                 f'text-anchor="end">{esc(pos)} &middot; {esc(L.label(lg))}</text>')
        o.append(f'<text class="row-sub" x="{pad_l - 10}" y="{cy + 15}" '
                 f'text-anchor="end">n={r["n"]}</text>')
        o.append(f'<rect x="{x0:.1f}" y="{cy - 9}" width="{max(2, x1-x0):.1f}" '
                 f'height="18" rx="4" fill="var(--s-{lg})" '
                 f'data-tip="{esc(L.label(lg))} {pos}: club '
                 f'{r["club"]*mult:.{dec}f} to FIBA {r["fiba"]*mult:.{dec}f}, '
                 f'{r["n"]} players"/>')
        o.append(f'<text class="row-val" x="{width - 62}" y="{cy + 4}">'
                 f'{v:+.{dec}f}</text>')
    o.append('</svg>')
    return '\n'.join(o)


# --------------------------------------------------------------------------
# how the estimate is built, as a picture rather than a paragraph
# --------------------------------------------------------------------------
def model_diagram(width=720):
    box = ('fill:var(--surface);stroke:var(--ring);stroke-width:1')
    o = [f'<svg class="chart" viewBox="0 0 {width} 232" role="img" '
         f'aria-label="Two-level model">']
    rows = [
        (18, 'One player', 'club rate vs FIBA rate',
         'weighted by her sample size'),
        (96, 'One league', 'her gap pooled with the rest',
         'inverse-variance weighted'),
        (174, 'All leagues', 'league coefficients shrunk together',
         'random effects, DerSimonian-Laird'),
    ]
    for y, title, mid, sub in rows:
        o.append(f'<rect x="12" y="{y}" width="{width-24}" height="60" rx="10" '
                 f'style="{box}"/>')
        o.append(f'<text x="34" y="{y+26}" class="dg-t">{esc(title)}</text>')
        o.append(f'<text x="34" y="{y+45}" class="dg-s">{esc(mid)}</text>')
        o.append(f'<text x="{width-34}" y="{y+37}" class="dg-s" '
                 f'text-anchor="end">{esc(sub)}</text>')
        if y < 170:
            o.append(f'<path d="M{width/2} {y+60} l0 12 m-5 -5 l5 5 l5 -5" '
                     f'stroke="var(--axis)" stroke-width="2" fill="none"/>')
    o.append('</svg>')
    return '\n'.join(o)


# --------------------------------------------------------------------------
# player cards: a face, the two numbers, the change
# --------------------------------------------------------------------------
def player_cards(rows, stat, kind='shooting', n=8, best=True):
    """Cards for the biggest movers on one statistic.

    A face and two numbers carry the idea faster than a coefficient does: this
    player shot X at her club and Y in FIBA. The cards are illustration, not
    evidence -- the extremes are the thinnest samples, which the note says.
    """
    if not rows:
        return ''
    dec = 0 if kind == 'shooting' else 1
    unit = '%' if kind == 'shooting' else ''
    ranked = sorted(rows, key=lambda r: r['gap'], reverse=best)[:n]
    out = []
    for r in ranked:
        g = r['gap'] * (100 if kind == 'shooting' else 1)
        cv = r['club_rate'] * (100 if kind == 'shooting' else 1)
        fv = r['fiba_rate'] * (100 if kind == 'shooting' else 1)
        cls = 'up' if g > 0 else 'down'
        img = (f'<img class="pc-face" src="{esc(r["headshot"])}" alt="" '
               f'loading="lazy">' if r.get('headshot')
               else '<div class="pc-face pc-blank"></div>')
        pos = esc(r.get('position') or '')
        out.append(f'''<div class="pcard">
  <div class="pc-top">
    {img}
    <div class="pc-id">
      <div class="pc-name">{esc(r["name"])}</div>
      <div class="pc-meta"><span class="pill" style="background:var(--s-{r["league"]})">{esc(L.label(r["league"]))}</span>
        <span class="pc-club">{pos}{" &middot; " if pos else ""}{esc((r.get("team") or "")[:22])}</span></div>
    </div>
  </div>
  <div class="pc-nums">
    <div class="pc-n"><span class="pc-lab">club</span><span class="pc-v">{cv:.{dec}f}{unit}</span></div>
    <div class="pc-arrow">&rarr;</div>
    <div class="pc-n"><span class="pc-lab">FIBA</span><span class="pc-v">{fv:.{dec}f}{unit}</span></div>
    <div class="pc-delta {cls}">{g:+.{dec}f}</div>
  </div>
</div>''')
    return f'<div class="pcards">{"".join(out)}</div>'


# --------------------------------------------------------------------------
# league scorecard: every statistic for one league, as one block
# --------------------------------------------------------------------------
def scorecard(cells, lg, stats, kindof, width=330):
    """One card per league: every coefficient as a diverging mini-bar.

    The forest plots carry the intervals; this carries the shape. A reader
    should be able to see in one glance that a league is negative across
    shooting and flat across everything else.
    """
    rows = []
    for stat in stats:
        c = cells.get((stat, lg))
        if not c:
            continue
        kind = kindof.get(stat, 'shooting')
        mult = 100.0 if kind == 'shooting' else 1.0
        v = c['raw_gap'] * mult
        lo = (c['raw_gap'] - 1.96 * c['se_raw']) * mult
        hi = (c['raw_gap'] + 1.96 * c['se_raw']) * mult
        rows.append((stat, kind, v, lo <= 0 <= hi, c['n']))
    if not rows:
        return ''
    # one scale per family so bars stay comparable within the card
    span = {k: max([abs(v) for _, kk, v, _, _ in rows if kk == k] or [1]) * 1.15
            for k in ('shooting', 'rate')}
    out = [f'<div class="sc"><div class="sc-head" '
           f'style="background:var(--s-{lg})">{esc(L.label(lg))} &rarr; FIBA</div>'
           f'<div class="sc-body">']
    for stat, kind, v, ns, n in rows:
        pct = min(49.0, abs(v) / span[kind] * 49.0)
        side = 'left:50%' if v >= 0 else f'right:50%'
        dec = 1 if kind == 'shooting' else 2
        cls = 'ns' if ns else 'sig'
        out.append(
            f'<div class="sc-row" data-tip="{esc(stat)}: {v:+.{dec}f} '
            f'{"pts" if kind == "shooting" else "per 40"}, {n} players'
            f'{" — interval covers zero" if ns else ""}">'
            f'<span class="sc-lab">{esc(stat)}</span>'
            f'<span class="sc-track"><i class="sc-bar {cls}" '
            f'style="{side};width:{pct:.1f}%'
            f'{"" if ns else f";background:var(--s-{lg})"}"></i></span>'
            f'<span class="sc-val {cls}">{v:+.{dec}f}</span></div>')
    out.append('</div></div>')
    return ''.join(out)


# --------------------------------------------------------------------------
# translation ladder: what a given club number becomes at FIBA
# --------------------------------------------------------------------------
def ladder(gaps, lg, label, lo=35, hi=60, step=5):
    """A row per club percentage, showing what it becomes at FIBA."""
    g = gaps.get(lg)
    if g is None:
        return ''
    out = [f'<div class="ld"><div class="ld-head" '
           f'style="color:var(--s-{lg})">{esc(label)}</div>']
    for c in range(lo, hi + 1, step):
        f = c + g
        out.append(
            f'<div class="ld-row"><span class="ld-c">{c}%</span>'
            f'<span class="ld-ar">&rarr;</span>'
            f'<span class="ld-f" style="color:var(--s-{lg})">{f:.0f}%</span>'
            f'</div>')
    out.append('</div>')
    return ''.join(out)


# --------------------------------------------------------------------------
# the court: where production is lost, drawn on the floor it happens on
# --------------------------------------------------------------------------
def court(cells, lg, width=330):
    """Half-court with each shot zone shaded by how well it translates.

    Three coefficients map onto three places on the floor -- inside the arc,
    behind it, and the free-throw line -- so the finding can be read as a
    picture of the court rather than as a table. Shading is a diverging scale
    about zero: cool where a league holds up, warm where it does not. Numbers
    are printed on every zone, so colour is never the only channel.
    """
    H = 300
    pad = 10
    W = width
    cw = W - pad * 2            # court width  (15 m)
    ch = H - pad * 2            # half length  (14 m)
    m2px = cw / 15.0
    cx = pad + cw / 2
    base = H - pad              # baseline

    def gap(stat):
        c = cells.get((stat, lg))
        return (c['raw_gap'] * 100, c['n']) if c else (None, 0)

    def shade(v):
        """Diverging fill: warm for a loss, cool for a gain, grey near zero."""
        if v is None:
            return 'var(--grid)'
        t = max(-1.0, min(1.0, v / 9.0))
        if t < 0:
            return f'rgba(208,59,59,{0.10 + 0.42 * abs(t):.3f})'
        return f'rgba(42,120,214,{0.10 + 0.42 * t:.3f})'

    two, n2 = gap('two point')
    three, n3 = gap('three point')
    ft, nft = gap('free throw')

    rim_y = base - 1.575 * m2px
    r3 = 6.75 * m2px
    o = [f'<svg class="chart court" viewBox="0 0 {W} {H}" role="img" '
         f'aria-label="Half court shaded by translation">']
    # behind the arc = everything outside the three-point line
    o.append(f'<path d="M{pad} {pad} H{pad+cw} V{base} H{pad} Z" '
             f'fill="{shade(three)}"/>')
    # inside the arc
    o.append(f'<path d="M{cx-r3} {base} A{r3} {r3} 0 0 1 {cx+r3} {base} Z" '
             f'fill="{shade(two)}"/>')
    # the paint, and the free-throw circle on top of it
    pw, pl = 4.9 * m2px, 5.8 * m2px
    o.append(f'<rect x="{cx-pw/2}" y="{base-pl}" width="{pw}" height="{pl}" '
             f'fill="{shade(two)}" stroke="var(--axis)" stroke-width="1.5"/>')
    o.append(f'<circle cx="{cx}" cy="{base-pl}" r="{1.8*m2px}" fill="{shade(ft)}" '
             f'stroke="var(--axis)" stroke-width="1.5"/>')
    # court furniture
    o.append(f'<path d="M{cx-r3} {base} A{r3} {r3} 0 0 1 {cx+r3} {base}" '
             f'fill="none" stroke="var(--axis)" stroke-width="1.5"/>')
    o.append(f'<rect x="{pad}" y="{pad}" width="{cw}" height="{ch}" fill="none" '
             f'stroke="var(--axis)" stroke-width="1.5"/>')
    o.append(f'<circle cx="{cx}" cy="{rim_y}" r="{0.45*m2px}" fill="none" '
             f'stroke="var(--ink-3)" stroke-width="2"/>')

    def badge(x, y, v, n, name):
        if v is None:
            return
        o.append(f'<g data-tip="{esc(name)}: {v:+.1f} pts, {n} players">')
        o.append(f'<rect x="{x-32}" y="{y-15}" width="64" height="30" rx="8" '
                 f'fill="var(--surface)" stroke="var(--ring)"/>')
        o.append(f'<text x="{x}" y="{y-1}" text-anchor="middle" '
                 f'class="ct-v">{v:+.1f}</text>')
        o.append(f'<text x="{x}" y="{y+11}" text-anchor="middle" '
                 f'class="ct-l">{esc(name)}</text></g>')

    badge(cx, base - pl * 0.55, two, n2, 'inside')
    badge(cx, base - pl - 1.8 * m2px - 26, ft, nft, 'free throw')
    badge(pad + cw * 0.17, pad + ch * 0.22, three, n3, 'arc')
    o.append('</svg>')
    return (f'<div class="ct-wrap"><div class="ct-head" '
            f'style="background:var(--s-{lg})">{esc(L.label(lg))}</div>'
            + ''.join(o) + '</div>')


# --------------------------------------------------------------------------
# slope chart: one line per player, club on the left, FIBA on the right
# --------------------------------------------------------------------------
def slope(rows, keys, stat, width=720, height=330):
    """Every matched player as a line from her club rate to her FIBA rate."""
    rows = [r for r in rows if r['stat'] == stat]
    if not rows:
        return ''
    pad_t, pad_b, lx, rx = 26, 26, 150, width - 150
    ih = height - pad_t - pad_b
    vals = [r['club_rate'] for r in rows] + [r['fiba_rate'] for r in rows]
    lo, hi = min(vals), max(vals)
    pad_v = (hi - lo) * 0.08 or 1
    lo, hi = lo - pad_v, hi + pad_v

    def y(v):
        return pad_t + ih - (v - lo) / (hi - lo) * ih

    o = [f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" '
         f'aria-label="Club rate to FIBA rate, one line per player">']
    o.append(f'<line class="grid" x1="{lx}" y1="{pad_t}" x2="{lx}" '
             f'y2="{pad_t+ih}"/>')
    o.append(f'<line class="grid" x1="{rx}" y1="{pad_t}" x2="{rx}" '
             f'y2="{pad_t+ih}"/>')
    o.append(f'<text class="ax" x="{lx}" y="{pad_t-10}" '
             f'text-anchor="middle">club</text>')
    o.append(f'<text class="ax" x="{rx}" y="{pad_t-10}" '
             f'text-anchor="middle">FIBA</text>')
    for r in rows:
        col = f"var(--s-{r['league']})"
        down = r['fiba_rate'] < r['club_rate']
        o.append(
            f'<line x1="{lx}" y1="{y(r["club_rate"]):.1f}" x2="{rx}" '
            f'y2="{y(r["fiba_rate"]):.1f}" stroke="{col}" stroke-width="1.6" '
            f'opacity="{0.55 if down else 0.75}" '
            f'data-tip="{esc(r["name"])} ({esc(L.label(r["league"]))}) '
            f'{100*r["club_rate"]:.0f}% &rarr; {100*r["fiba_rate"]:.0f}%"/>')
    # league means, drawn thick on top
    means = []
    for lg in keys:
        sub = [r for r in rows if r['league'] == lg]
        if sub:
            means.append((lg,
                          sum(r['club_rate'] for r in sub) / len(sub),
                          sum(r['fiba_rate'] for r in sub) / len(sub)))
    for lg, mc, mf in means:
        o.append(f'<line x1="{lx}" y1="{y(mc):.1f}" x2="{rx}" y2="{y(mf):.1f}" '
                 f'stroke="var(--surface)" stroke-width="7"/>')
        o.append(f'<line x1="{lx}" y1="{y(mc):.1f}" x2="{rx}" y2="{y(mf):.1f}" '
                 f'stroke="var(--s-{lg})" stroke-width="3.5"/>')

    # Labels, nudged apart where two leagues land on nearly the same value.
    # Both start around 51% club, so without this they print on top of each
    # other and neither is readable.
    def place(items, getter):
        out, used = [], []
        for lg, mc, mf in sorted(items, key=lambda t: getter(t)):
            yy = y(getter((lg, mc, mf)))
            while any(abs(yy - u) < 15 for u in used):
                yy += 15
            used.append(yy)
            out.append((lg, mc, mf, yy))
        return out

    for lg, mc, mf, yy in place(means, lambda t: t[1]):
        o.append(f'<text class="sl-lab" x="{lx-12}" y="{yy+4:.1f}" '
                 f'text-anchor="end" fill="var(--s-{lg})">'
                 f'{esc(L.label(lg))} {100*mc:.0f}%</text>')
    for lg, mc, mf, yy in place(means, lambda t: t[2]):
        o.append(f'<text class="sl-lab" x="{rx+12}" y="{yy+4:.1f}" '
                 f'fill="var(--s-{lg})">{esc(L.label(lg))} {100*mf:.0f}%</text>')
    o.append('</svg>')
    return ''.join(o)


def legend(keys):
    items = ''.join(
        f'<span class="lg-item"><span class="sw" style="background:'
        f'var(--s-{k})"></span>{esc(L.label(k))}</span>' for k in keys)
    return f'<div class="legend">{items}</div>'


def main():
    co = json.load(open(DATA / 'coefficients.json'))
    pairs = json.load(open(DATA / 'matched_pairs.json'))
    rb_path = DATA / 'robustness.json'
    rb = json.load(open(rb_path)) if rb_path.exists() else {}
    cells = {(c['stat'], c['league']): c for c in co['cells']}
    KINDOF = {c['stat']: c.get('kind', 'shooting') for c in co['cells']}

    def sc(stat):
        return 100.0 if KINDOF.get(stat, 'shooting') == 'shooting' else 1.0

    def kd(stat):
        return KINDOF.get(stat, 'shooting')
    keys = [l['key'] for l in co.get('leagues', [])] or ['ncaa', 'wnba']
    ref = co.get('reference', 'wnba')
    ctl_name = co.get('control', 'free throw')
    adj = {(a['stat'], a['league']): a for a in co.get('adjusted', [])}
    diffs = co['diffs']
    # differences quoted against the reference league, which is the comparison
    # a selector is actually making
    ref_diffs = [d for d in diffs if d.get('vs_reference')]

    css_light = ' '.join(f"--s-{k}:{LEAGUE[k]['light']};" for k in keys)
    css_dark = ' '.join(f"--s-{k}:{LEAGUE[k]['dark']};" for k in keys)

    comps = co.get('competitions', [])

    # ---- headline tiles ---------------------------------------------------
    def signed(d):
        """Orient a difference as 'other league minus reference'."""
        if d['b'] == ref:
            return d['diff_raw'], d['diff_ci_lo'], d['diff_ci_hi'], d['a']
        return (-d['diff_raw'], -d['diff_ci_hi'], -d['diff_ci_lo'], d['b'])

    tiles = []
    for stat in ORDER:
        for d in [x for x in ref_diffs if x['stat'] == stat]:
            v, lo, hi, other = signed(d)
            k = kd(stat); f = sc(stat)
            v, lo, hi = v * f, lo * f, hi * f
            if d['is_control']:
                verdict, cls = 'control — passes' if lo <= 0 <= hi \
                    else 'control — FAILS', 'ctl' if lo <= 0 <= hi else 'ns'
            elif lo <= 0 <= hi:
                verdict, cls = 'not distinguishable from zero', 'ns'
            else:
                verdict, cls = 'excludes zero', 'sig'
            tiles.append(f'''<div class="tile {cls}" style="border-left-color:var(--s-{other})">
      <div class="t-stat">{esc(stat)} &middot; {esc(L.label(other))}</div>
      <div class="t-val">{fmt(v, k)}</div>
      <div class="t-ci">95% CI {fmt(lo, k)} to {fmt(hi, k)} {esc(UNIT[k])}</div>
      <div class="t-verdict">{esc(verdict)}</div>
    </div>''')

    # ---- per-league coefficient rows -------------------------------------
    f_rows, f_rate_rows = [], []
    for stat in ORDER:
        for lg in keys:
            c = cells.get((stat, lg))
            if not c:
                continue
            tgt = f_rows if kd(stat) == 'shooting' else f_rate_rows
            tgt.append({
                'label': f"{stat} · {L.label(lg)}",
                'sub': f"n={c['n']} · own weight {c['own_weight']:.0%}",
                'value': c['shrunk'] * sc(stat),
                'lo': c['ci_lo'] * sc(stat), 'hi': c['ci_hi'] * sc(stat),
                'league': lg,
                'hollow': c['ci_lo'] <= 0 <= c['ci_hi'],
                'note': 'control statistic' if c['is_control'] else
                        (f"club {100 * c['club']:.1f}% → FIBA {100 * c['fiba']:.1f}%"
                         if kd(stat) == 'shooting' else
                         f"club {c['club']:.2f} → FIBA {c['fiba']:.2f} per 40")})

    d_rows, d_rate_rows = [], []
    for stat in ORDER:
        f = sc(stat)
        for d in [x for x in diffs if x['stat'] == stat]:
            if d.get('vs_reference'):
                v, lo, hi, other = signed(d)
                lab = f'{L.label(other)} − {L.label(ref)}'
            else:
                v, lo, hi = d['diff_raw'], d['diff_ci_lo'], d['diff_ci_hi']
                other = None
                lab = d['pair'].replace(' - ', ' − ')
            crosses = lo <= 0 <= hi
            # Scale once, here, into display units. Scaling in two places is
            # what rendered -10.22 points as -1021.6.
            (d_rows if kd(stat) == 'shooting' else d_rate_rows).append({
                'label': stat, 'sub': lab,
                'value': v * f, 'lo': lo * f, 'hi': hi * f,
                'league': other, 'hollow': crosses,
                'note': 'interval covers zero' if crosses
                        else 'interval excludes zero'})

    # ---- audit table -----------------------------------------------------
    by_player = defaultdict(dict)
    for p in pairs:
        k = (p['name'], p['league'])
        by_player[k]['meta'] = p
        by_player[k][p['stat']] = p
    trows = []
    for (name, lg), rec in sorted(by_player.items(), key=lambda kv: kv[0][0]):
        m = rec['meta']
        tds = [f'<td class="nm">{esc(name)}'
               f'<span class="nm-sub">{esc(m.get("position") or "")}'
               f'{" · " if m.get("position") else ""}'
               f'{esc((m.get("team") or "")[:18])}</span></td>',
               f'<td><span class="pill" style="background:var(--s-{lg})">'
               f'{esc(L.label(lg))}</span></td>',
               f'<td class="sub">{esc(m["nation"] or "")}</td>']
        for stat in ORDER:
            q = rec.get(stat)
            if not q:
                tds.append('<td class="num empty">—</td>')
                continue
            # Units again: a shooting rate is a percentage, a counting rate is
            # already per 40 minutes. Scaling both by 100 printed 3.16 offensive
            # rebounds per 40 as "316".
            k = KINDOF.get(stat, 'shooting')
            mult = 100.0 if k == 'shooting' else 1.0
            dec = 0 if k == 'shooting' else 1
            u = '%' if k == 'shooting' else ''
            c, f = q['club_rate'] * mult, q['fiba_rate'] * mult
            g = q['gap'] * mult
            det = (f'club {q["club_made"]:.0f}/{q["club_att"]:.0f} · '
                   f'FIBA {q["fiba_made"]:.0f}/{q["fiba_att"]:.0f}'
                   if k == 'shooting' else
                   f'club {q["club_made"]:.0f} in {q["club_att"]:.0f} min · '
                   f'FIBA {q["fiba_made"]:.0f} in {q["fiba_att"]:.0f} min')
            cls = 'up' if g > 0 else 'down'
            tds.append(
                f'<td class="num" title="{esc(det)}">'
                f'<span class="ce">{c:.{dec}f}{u}</span>'
                f'<span class="car">&rarr;</span>'
                f'<span class="ce">{f:.{dec}f}{u}</span>'
                f'<span class="cg {cls}">{g:+.{dec}f}</span></td>')
        trows.append(f'<tr data-league="{lg}" data-name="{esc(name.lower())}">'
                     + ''.join(tds) + '</tr>')

    boards = ''.join(
        f'<div class="scat-wrap" data-stat="{esc(st)}" '
        f'{"hidden" if st != "two point" else ""}>'
        + leaderboard([r for r in pairs if r['stat'] == st],
                      kind=KINDOF.get(st, 'shooting')) + '</div>'
        for st in ORDER)

    # translation table for the calculator: stat -> league -> the shift that
    # converts a club figure onto the reference league's scale
    conv = {}
    for d in diffs:
        if not d.get('vs_reference'):
            continue
        v, lo, hi, other = signed(d)
        conv.setdefault(d['stat'], {})[other] = {'d': v, 'lo': lo, 'hi': hi}
    conv_json = json.dumps(conv)
    ref_json = json.dumps(L.label(ref))

    scats = ''.join(
        f'<div class="scat-wrap" data-stat="{esc(s)}" '
        f'{"hidden" if s != "two point" else ""}>'
        f'<h4>{esc(s)}</h4>'
        + scatter([p for p in pairs if p['stat'] == s],
                  kind=KINDOF.get(s, 'shooting')) + '</div>'
        for s in ORDER)

    comp_rows = ''.join(
        f'<tr><td>{esc(c["competition"])}</td>'
        f'<td class="num">{c["players"]}</td></tr>' for c in comps)

    # Dated from the fit, never from the clock: the page is a committed build
    # artefact and CI fails it if a rebuild differs, so today's date would make
    # it stale every midnight.
    n_tot = co['matched']['total']
    by_lg = co['matched']['by_league']
    built = co.get('fitted_on') or 'unknown'
    ref_label = L.label(ref)
    pos_rows = co.get('position', [])
    pos_shoot = position_bars([r for r in pos_rows
                               if r['stat'] == 'two point'], keys, kind='shooting')
    pos_reb = position_bars([r for r in pos_rows
                             if r['stat'] == 'def rebounds'], keys, kind='rate')

    # per-league absolute gaps, as hero figures
    def cellv(stat, lg):
        c = cells.get((stat, lg))
        if not c:
            return None
        f = sc(stat)
        return (c['raw_gap'] * f,
                (c['raw_gap'] - 1.96 * c['se_raw']) * f,
                (c['raw_gap'] + 1.96 * c['se_raw']) * f, kd(stat))

    hero = []
    # One league per row, so a reader compares across statistics first and the
    # two leagues sit directly above and below each other.
    for lg in keys:
        for stat in ('two point', 'three point', 'def rebounds', 'steals'):
            r = cellv(stat, lg)
            if not r:
                continue
            v, lo, hi, k = r
            cls = 'ns' if lo <= 0 <= hi else 'sig'
            hero.append(f'''<div class="tile {cls}" style="border-left-color:var(--s-{lg})">
      <div class="t-stat">{esc(L.label(lg))} &rarr; FIBA</div>
      <div class="t-sub2">{esc(stat)}</div>
      <div class="t-val">{fmt(v, k)}</div>
      <div class="t-ci">{fmt(lo, k)} to {fmt(hi, k)} {esc(UNIT[k])}</div>
    </div>''')

    hero_html = ''.join(hero)

    courts = ''.join(court(cells, lg) for lg in keys)
    cards_all = ''.join(scorecard(cells, lg, ORDER, KINDOF) for lg in keys)
    gaps2 = {lg: (cells[('two point', lg)]['raw_gap'] * 100)
             for lg in keys if ('two point', lg) in cells}
    ladders = ''.join(ladder(gaps2, lg, f'{L.label(lg)} two-point')
                      for lg in keys)
    slopes = ''.join(
        f'<div class="scat-wrap" data-stat="{esc(st)}" '
        f'{"hidden" if st != "two point" else ""}>'
        + slope(pairs, keys, st) + '</div>'
        for st in SHOOTING)

    tp = [r for r in pairs if r['stat'] == 'two point']
    cards_down = player_cards([r for r in tp if r['league'] == 'ncaa'],
                              'two point', best=False, n=6)
    cards_up = player_cards([r for r in tp if r['league'] == 'wnba'],
                            'two point', best=True, n=6)

    # the headline as a plain sentence, computed not typed
    def gap_of(stat, lg):
        c = cells.get((stat, lg))
        return c['raw_gap'] * sc(stat) if c else 0.0

    ex_club = 50
    ex_ncaa = ex_club + gap_of('two point', 'ncaa')
    ex_wnba = ex_club + gap_of('two point', 'wnba')
    stat_btns_slope = ''.join(
        f'<button class="btn" data-scat="{esc(st)}" '
        f'aria-pressed="{str(st == "two point").lower()}">{esc(st)}</button>'
        for st in SHOOTING)
    stat_btns = ''.join(
        f'<button class="btn" data-scat="{esc(st)}" '
        f'aria-pressed="{str(st == "two point").lower()}">{esc(st)}</button>'
        for st in ORDER)
    calc_stats = ''.join(f'<option value="{esc(st)}">{esc(st)}</option>'
                         for st in ORDER)
    calc_leagues = ''.join(
        f'<option value="{k}">{esc(L.label(k))}</option>'
        for k in keys if k != ref)
    league_opts = ''.join(
        f'<option value="{k}">{esc(L.label(k))} only</option>'
        for k in keys)
    _ls = [L.label(k) for k in keys]
    league_list = (' and '.join(_ls) if len(_ls) < 3
                   else ', '.join(_ls[:-1]) + ' and ' + _ls[-1])
    league_counts = ', '.join(f"{by_lg.get(k, 0)} {L.label(k)}" for k in keys)
    ctl_line = '; '.join(
        f"<strong>{100 * cells[(ctl_name, k)]['raw_gap']:+.1f}</strong> "
        f"for the {esc(L.label(k))}"
        for k in keys if (ctl_name, k) in cells)
    n_qual = len({(p['name'], p['league']) for p in pairs})
    # ---- robustness ------------------------------------------------------
    thr_html = infl_html = comp_html = ''
    if rb:
        hdr = ''.join(f'<th class="num">{esc(x)}</th>' for x in ORDER)
        trs = []
        for r in rb.get('thresholds', []):
            tds = []
            for st in ORDER:
                d = r['stats'].get(st)
                if not d:
                    tds.append('<td class="num empty">—</td>')
                    continue
                crosses = d['lo'] <= 0 <= d['hi']
                mark = '' if crosses else ' class="hit-zero"'
                tds.append(
                    f'<td class="num"><span{mark}>{100 * d["diff"]:+.1f}</span>'
                    f'<span class="gp"> [{100 * d["lo"]:+.1f}, '
                    f'{100 * d["hi"]:+.1f}] n{d["min_n"]}</span></td>')
            trs.append(f'<tr><td class="num">{r["min_club"]}</td>'
                       f'<td class="num">{r["min_fiba"]}</td>'
                       + ''.join(tds) + '</tr>')
        thr_html = (f'<table><thead><tr><th class="num">min club</th>'
                    f'<th class="num">min FIBA</th>{hdr}</tr></thead>'
                    f'<tbody>{"".join(trs)}</tbody></table>')

        parts = []
        for key, lab in (('influence', 'two point'),
                         ('influence_3pt', 'three point')):
            i = rb.get(key)
            if not i:
                continue
            parts.append(
                f'<li><strong>{esc(lab)}</strong>: largest swing '
                f'{100 * i["max_abs_swing"]:.2f} pts across {i["n_refits"]} '
                f'refits, on removing {esc(i["max_swing_player"] or "—")} '
                f'(base {100 * i["base"]:+.2f}).</li>')
        infl_html = f'<ul>{"".join(parts)}</ul>'

        comps_r = rb.get('offset_by_competition', [])
        if comps_r:
            # Strip only a trailing women's marker. An unanchored replace of
            # ' W' turned "FIBA World Championships" into "FIBAorld".
            def _clean(n):
                return re.sub(r'\s*\(?\s*W\s*\)?\s*$', '', n).strip()

            rows_c = [{'label': _clean(c['competition'])[:30],
                       'sub': f"n={c['n']}",
                       'value': c['gap'] * 100, 'lo': c['gap'] * 100,
                       'hi': c['gap'] * 100,
                       'league': None, 'hollow': False,
                       'note': f"free-throw gap, {c['n']} players"}
                      for c in comps_r]
            # wider gutter: competition names are far longer than stat names
            comp_html = forest(rows_c, row_h=36, pad_l=230, pad_r=70, unit='pts')

    ctl_ds = [d for d in diffs if d['is_control']]
    ctl_max = max((abs(d['diff_raw']) for d in ctl_ds), default=0.0) * 100
    ctl_span = max((d['diff_ci_hi'] - d['diff_ci_lo'] for d in ctl_ds),
                   default=0.0) * 100
    off = co.get('offset') or 0.0

    html = f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FIBA League Translation</title>
<style>
:root {{
  color-scheme: light;
  --page:#f9f9f7; --surface:#fcfcfb;
  --ink-1:#0b0b0b; --ink-2:#52514e; --ink-3:#898781;
  --grid:#e1e0d9; --axis:#c3c2b7; --ring:rgba(11,11,11,.10);
  {css_light}
  --good:#0ca30c; --warn:#fab219; --crit:#d03b3b;
  --warn-ink:#8a5a00;
}}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme="light"]) {{
    color-scheme: dark;
    --page:#0d0d0d; --surface:#1a1a19;
    --ink-1:#f0efec; --ink-2:#c3c2b7; --ink-3:#898781;
    --grid:#2c2c2a; --axis:#383835; --ring:rgba(255,255,255,.10);
  --warn-ink:#e0a93a;
    --warn-ink:#e0a93a;
    {css_dark}
  }}
}}
:root[data-theme="dark"] {{
  color-scheme: dark;
  --page:#0d0d0d; --surface:#1a1a19;
  --ink-1:#f0efec; --ink-2:#c3c2b7; --ink-3:#898781;
  --grid:#2c2c2a; --axis:#383835; --ring:rgba(255,255,255,.10);
  --warn-ink:#e0a93a;
  {css_dark}
}}
* {{ box-sizing:border-box }}
body {{
  margin:0; background:var(--page); color:var(--ink-1);
  font:15px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif;
}}
.wrap {{ max-width:1000px; margin:0 auto; padding:0 16px 80px }}
header {{ padding:52px 0 8px }}
h1 {{ font-size:30px; line-height:1.2; margin:0 0 10px; letter-spacing:-.02em }}
.lede {{ font-size:17px; color:var(--ink-2); max-width:62ch; margin:0 0 6px }}
.meta {{ font-size:13px; color:var(--ink-3); margin-top:14px }}
section {{ margin-top:44px }}
h2 {{ font-size:13px; text-transform:uppercase; letter-spacing:.09em;
     color:var(--ink-3); margin:0 0 16px; font-weight:650 }}
h3 {{ font-size:19px; margin:0 0 8px }}
h4 {{ font-size:13px; color:var(--ink-2); margin:0 0 6px; font-weight:600 }}
p {{ max-width:68ch; color:var(--ink-2); margin:0 0 12px }}
p strong {{ color:var(--ink-1) }}
.card {{ background:var(--surface); border:1px solid var(--ring);
        border-radius:12px; padding:22px }}
.tiles {{ display:grid; gap:12px; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)) }}
.tile {{ background:var(--surface); border:1px solid var(--ring);
        border-radius:12px; padding:16px 18px; border-left:3px solid var(--ink-3) }}
.tile.sig {{ border-left-color:var(--s-ncaa) }}
.tile.ns  {{ border-left-color:var(--axis) }}
.tile.ctl {{ border-left-color:var(--good) }}
.t-stat {{ font-size:12px; text-transform:uppercase; letter-spacing:.07em;
          color:var(--ink-3); font-weight:650 }}
.t-val {{ font-size:34px; font-weight:680; letter-spacing:-.02em; margin:4px 0 2px }}
.t-ci {{ font-size:12.5px; color:var(--ink-2); font-variant-numeric:tabular-nums }}
.t-verdict {{ font-size:12.5px; margin-top:7px; font-weight:600 }}
.tile.sig .t-verdict {{ color:var(--s-ncaa) }}
.tile.ns  .t-verdict {{ color:var(--ink-3) }}
.tile.ctl .t-verdict {{ color:var(--good) }}
.chart {{ width:100%; height:auto; display:block; overflow:visible }}
.scat {{ max-width:700px; margin:0 auto }}
.zone-lab {{ fill:var(--ink-3); font-size:11px; font-weight:600;
  text-transform:uppercase; letter-spacing:.06em }}
.grid {{ stroke:var(--grid); stroke-width:1 }}
.zero {{ stroke:var(--axis); stroke-width:2 }}
.zero-lab, .tick, .ax {{ fill:var(--ink-3); font-size:11px }}
.ident {{ stroke:var(--axis); stroke-width:2; stroke-dasharray:4 4 }}
.ident-lab {{ fill:var(--ink-3); font-size:11px }}
.row-lab {{ fill:var(--ink-1); font-size:13px; font-weight:560 }}
.row-sub {{ fill:var(--ink-3); font-size:11px }}
.row-val {{ fill:var(--ink-2); font-size:12px; font-variant-numeric:tabular-nums }}
.ci {{ stroke-width:2 }}
.cap {{ stroke-width:2 }}
.dot {{ stroke-width:2; paint-order:stroke }}
.pt {{ stroke:var(--surface); stroke-width:2 }}
.hit {{ fill:transparent }}
.hit:hover ~ .dot {{ r:8 }}
.legend {{ display:flex; gap:18px; margin:2px 0 10px; font-size:12.5px;
          color:var(--ink-2) }}
.lg-item {{ display:flex; align-items:center; gap:7px }}
.sw {{ width:11px; height:11px; border-radius:3px; display:inline-block }}
.row2 {{ display:grid; gap:22px; grid-template-columns:1fr 1fr }}
@media (max-width:760px) {{ .row2 {{ grid-template-columns:1fr }} }}
table {{ width:100%; border-collapse:collapse; font-size:13px }}
th {{ text-align:left; font-size:11px; text-transform:uppercase;
     letter-spacing:.06em; color:var(--ink-3); font-weight:650;
     padding:8px 10px; border-bottom:1px solid var(--axis); position:sticky;
     top:0; background:var(--surface) }}
td {{ padding:7px 10px; border-bottom:1px solid var(--grid) }}
td.num, th.num {{ text-align:right; font-variant-numeric:tabular-nums }}
td.nm {{ font-weight:560 }}
td.sub {{ color:var(--ink-3); font-size:12px }}
td.empty {{ color:var(--ink-3) }}
.nm-sub {{ display:block; font-size:11px; color:var(--ink-3);
  font-weight:400; margin-top:1px }}
.ce {{ font-weight:600 }}
.car {{ color:var(--ink-3); margin:0 4px }}
.cg {{ display:block; font-size:11px; font-weight:650; margin-top:1px }}
.cg.up {{ color:var(--good) }}
.cg.down {{ color:var(--crit) }}
td.num {{ white-space:nowrap }}
.gp {{ color:var(--ink-3); font-size:11.5px }}
.hit-zero {{ font-weight:700; color:var(--ink-1) }}
.pill {{ font-size:11px; font-weight:650; padding:2px 7px; border-radius:20px;
        color:#fff }}
.tbl-wrap {{ max-height:560px; overflow:auto; border:1px solid var(--ring);
            border-radius:12px; background:var(--surface) }}
.controls {{ display:flex; gap:10px; flex-wrap:wrap; margin-bottom:12px;
            align-items:center }}
input[type=search], select {{ font:inherit; font-size:13px; padding:7px 11px;
  border:1px solid var(--axis); border-radius:8px; background:var(--surface);
  color:var(--ink-1) }}
.btn {{ font:inherit; font-size:12.5px; font-weight:600; padding:6px 13px;
  border:1px solid var(--axis); border-radius:20px; background:var(--surface);
  color:var(--ink-2); cursor:pointer }}
.btn[aria-pressed=true] {{ background:var(--ink-1); color:var(--page);
  border-color:var(--ink-1) }}
#tip {{ position:fixed; pointer-events:none; opacity:0; transition:opacity .1s;
  background:var(--ink-1); color:var(--page); font-size:12px; padding:7px 10px;
  border-radius:7px; max-width:320px; z-index:9; line-height:1.45 }}
.calc {{ display:grid; gap:22px; grid-template-columns:1.1fr .9fr;
        align-items:center }}
@media (max-width:700px) {{ .calc {{ grid-template-columns:1fr }} }}
.calc-in {{ display:flex; flex-direction:column; gap:12px }}
.calc-in label {{ display:flex; align-items:center; gap:9px; font-size:14px;
  color:var(--ink-2) }}
.calc-in input {{ width:92px; font:inherit; font-size:15px; font-weight:650;
  padding:7px 10px; border:1px solid var(--axis); border-radius:8px;
  background:var(--surface); color:var(--ink-1);
  font-variant-numeric:tabular-nums }}
.unit {{ margin-left:-4px; color:var(--ink-3) }}
.calc-out {{ text-align:center; padding:18px; border-radius:10px;
  background:var(--page) }}
.co-lab {{ font-size:11.5px; text-transform:uppercase; letter-spacing:.07em;
  color:var(--ink-3); font-weight:650 }}
.co-val {{ font-size:46px; font-weight:680; letter-spacing:-.025em;
  margin:4px 0 2px; line-height:1 }}
.co-ci {{ font-size:12.5px; color:var(--ink-2);
  font-variant-numeric:tabular-nums }}
.co-note {{ font-size:12px; color:var(--ink-3); margin-top:8px }}
.lb-wrap {{ display:grid; gap:26px; grid-template-columns:1fr 1fr }}
@media (max-width:760px) {{ .lb-wrap {{ grid-template-columns:1fr }} }}
.lb-row {{ display:grid; grid-template-columns:1fr auto 86px 38px; gap:9px;
  align-items:center; padding:4px 0; font-size:12.5px }}
.lb-nm {{ white-space:nowrap; overflow:hidden; text-overflow:ellipsis;
  font-weight:560 }}
.lb-bar {{ background:var(--grid); border-radius:3px; height:8px;
  position:relative; overflow:hidden }}
.lb-bar i {{ position:absolute; left:0; top:0; bottom:0; border-radius:3px;
  display:block }}
.lb-val {{ text-align:right; font-variant-numeric:tabular-nums;
  color:var(--ink-2); font-weight:600 }}
.t-sub2 {{ font-size:12px; color:var(--ink-2); font-weight:600;
  text-transform:capitalize; margin-top:1px }}
.dg-t {{ fill:var(--ink-1); font-size:14px; font-weight:650 }}
.dg-s {{ fill:var(--ink-2); font-size:12px }}
.eq {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:13px;
  background:var(--page); border:1px solid var(--ring); border-radius:8px;
  padding:9px 12px; margin-bottom:8px; color:var(--ink-1) }}
/* plain-language opener */
.explain {{ margin-top:30px }}
.ex-grid {{ display:grid; grid-template-columns:1fr auto 1fr; gap:16px;
  align-items:center }}
@media (max-width:700px) {{ .ex-grid {{ grid-template-columns:1fr }}
  .ex-vs {{ display:none }} }}
.ex-box {{ background:var(--surface); border:1px solid var(--ring);
  border-radius:16px; padding:22px; text-align:center }}
.ex-cap {{ font-size:12.5px; color:var(--ink-3) }}
.ex-lg {{ font-size:15px; font-weight:750; letter-spacing:.04em;
  text-transform:uppercase; margin:2px 0 6px }}
.ex-big {{ font-size:62px; font-weight:700; letter-spacing:-.03em;
  line-height:1; margin-bottom:6px }}
.ex-vs {{ text-align:center; color:var(--ink-3); font-size:13px;
  font-weight:650; text-transform:uppercase; letter-spacing:.08em }}
.ex-note {{ margin:16px auto 0; text-align:center; max-width:60ch;
  font-size:14px }}

/* player cards */
.pcards {{ display:grid; gap:12px;
  grid-template-columns:repeat(auto-fill,minmax(236px,1fr)) }}
.pcard {{ background:var(--surface); border:1px solid var(--ring);
  border-radius:14px; padding:13px 14px; overflow:hidden }}
.pc-top {{ display:flex; gap:11px; align-items:center; margin-bottom:11px }}
.pc-face {{ width:46px; height:46px; border-radius:50%; object-fit:cover;
  background:var(--page); flex:none }}
.pc-blank {{ background:var(--grid) }}
.pc-id {{ min-width:0 }}
.pc-name {{ font-size:14px; font-weight:650; white-space:nowrap;
  overflow:hidden; text-overflow:ellipsis }}
.pc-meta {{ display:flex; align-items:center; gap:6px; margin-top:3px }}
.pc-club {{ font-size:11.5px; color:var(--ink-3); white-space:nowrap;
  overflow:hidden; text-overflow:ellipsis }}
.pc-nums {{ display:flex; align-items:center; gap:9px }}
.pc-n {{ display:flex; flex-direction:column }}
.pc-lab {{ font-size:10px; text-transform:uppercase; letter-spacing:.07em;
  color:var(--ink-3); font-weight:650 }}
.pc-v {{ font-size:19px; font-weight:680; font-variant-numeric:tabular-nums }}
.pc-arrow {{ color:var(--ink-3); font-size:15px }}
.pc-delta {{ margin-left:auto; font-size:13px; font-weight:700;
  padding:3px 9px; border-radius:20px; font-variant-numeric:tabular-nums }}
.pc-delta.up {{ background:rgba(12,163,12,.14); color:var(--good) }}
.pc-delta.down {{ background:rgba(208,59,59,.14); color:var(--crit) }}
/* court */
.courts {{ display:grid; gap:16px;
  grid-template-columns:repeat(auto-fit,minmax(290px,1fr)) }}
.ct-wrap {{ background:var(--surface); border:1px solid var(--ring);
  border-radius:16px; overflow:hidden }}
.ct-head {{ color:#fff; font-size:12px; font-weight:750; letter-spacing:.08em;
  text-transform:uppercase; padding:8px 14px }}
.court {{ display:block; padding:10px }}
.ct-v {{ fill:var(--ink-1); font-size:14px; font-weight:700 }}
.ct-l {{ fill:var(--ink-3); font-size:9.5px; text-transform:uppercase;
  letter-spacing:.06em }}
/* scorecards */
.scards {{ display:grid; gap:14px;
  grid-template-columns:repeat(auto-fit,minmax(300px,1fr)) }}
.sc {{ background:var(--surface); border:1px solid var(--ring);
  border-radius:16px; overflow:hidden }}
.sc-head {{ color:#fff; font-size:12px; font-weight:750; letter-spacing:.08em;
  text-transform:uppercase; padding:9px 14px }}
.sc-body {{ padding:10px 14px 14px }}
.sc-row {{ display:grid; grid-template-columns:96px 1fr 54px; gap:9px;
  align-items:center; padding:4px 0; font-size:12.5px }}
.sc-lab {{ color:var(--ink-2); white-space:nowrap; overflow:hidden;
  text-overflow:ellipsis }}
.sc-track {{ position:relative; height:9px; background:var(--grid);
  border-radius:3px }}
.sc-track::after {{ content:''; position:absolute; left:50%; top:-2px;
  bottom:-2px; width:1px; background:var(--axis) }}
.sc-bar {{ position:absolute; top:0; bottom:0; border-radius:3px;
  display:block }}
.sc-bar.ns {{ background:var(--axis) }}
.sc-val {{ text-align:right; font-variant-numeric:tabular-nums;
  font-weight:650 }}
.sc-val.ns {{ color:var(--ink-3); font-weight:500 }}
/* ladders */
.ladders {{ display:grid; gap:14px;
  grid-template-columns:repeat(auto-fit,minmax(220px,1fr)) }}
.ld {{ background:var(--surface); border:1px solid var(--ring);
  border-radius:14px; padding:14px 16px }}
.ld-head {{ font-size:12px; font-weight:750; text-transform:uppercase;
  letter-spacing:.06em; margin-bottom:8px }}
.ld-row {{ display:flex; align-items:baseline; gap:10px; padding:4px 0;
  border-bottom:1px solid var(--grid); font-variant-numeric:tabular-nums }}
.ld-row:last-child {{ border-bottom:0 }}
.ld-c {{ width:46px; font-size:15px; color:var(--ink-2) }}
.ld-ar {{ color:var(--ink-3) }}
.ld-f {{ font-size:19px; font-weight:700 }}
.sl-lab {{ font-size:11.5px; font-weight:650 }}
.note {{ font-size:13px; color:var(--ink-3); margin-top:10px; max-width:68ch }}
ul {{ max-width:68ch; color:var(--ink-2); padding-left:20px }}
li {{ margin-bottom:7px }}
.flag {{ display:inline-block; font-size:11px; font-weight:650; padding:1px 7px;
  border-radius:4px; background:var(--grid); color:var(--ink-2); margin-right:6px }}
footer {{ margin-top:56px; padding-top:20px; border-top:1px solid var(--grid);
  font-size:12.5px; color:var(--ink-3) }}
a {{ color:var(--s-ncaa) }}
</style>
</head>
<body>
<div id="tip"></div>
<div class="wrap">

<header>
  <h1>How much of a club season survives the jump to FIBA?</h1>
  <p class="lede">Translation coefficients for {league_list}, measured against
  senior international competition as a common reference frame. Shooting and
  counting statistics, split by position.</p>
  <div class="meta">{n_tot} players matched across both environments
  ({by_lg.get('ncaa', 0)} NCAA, {by_lg.get('wnba', 0)} WNBA) ·
  senior FIBA 2025&ndash;2026 · fitted {built}</div>
</header>

<section class="explain">
  <div class="ex-grid">
    <div class="ex-box">
      <div class="ex-cap">A 50% two-point shooter in the</div>
      <div class="ex-lg" style="color:var(--s-ncaa)">NCAA</div>
      <div class="ex-big">{ex_ncaa:.0f}%</div>
      <div class="ex-cap">is what she shoots at FIBA</div>
    </div>
    <div class="ex-vs">vs</div>
    <div class="ex-box">
      <div class="ex-cap">A 50% two-point shooter in the</div>
      <div class="ex-lg" style="color:var(--s-wnba)">WNBA</div>
      <div class="ex-big">{ex_wnba:.0f}%</div>
      <div class="ex-cap">is what she shoots at FIBA</div>
    </div>
  </div>
  <p class="ex-note">Same player, same shot. College production flatters a
  shooter by roughly eight points once she faces professionals; WNBA production
  does not. That gap is what this page measures.</p>
</section>

<section>
  <h2>On the floor</h2>
  <h3>Where the production goes</h3>
  <div class="courts">{courts}</div>
  <p class="note">Each zone shaded by how a league's shooting survives the jump
  &mdash; warm where it falls, cool where it holds. Numbers printed on every
  zone, so colour never carries it alone.</p>
</section>

<section>
  <h2>The answer</h2>
  <h3>What each league is worth once a player reaches FIBA</h3>
  <div class="tiles">{hero_html}</div>
  <p class="note">Change in a player's own rate moving from that league to
  senior FIBA competition. Solid border: interval excludes zero.</p>
</section>

<section>
  <h2>Scorecards</h2>
  <h3>Every statistic, one block per league</h3>
  <div class="scards">{cards_all}</div>
  <p class="note">Bars share a scale within each family. Grey means the
  interval covers zero.</p>
</section>

<section>
  <h2>Every player</h2>
  <h3>Club rate on the left, FIBA on the right</h3>
  <div class="controls">{stat_btns_slope}</div>
  {legend(keys)}
  <div class="card">{slopes}</div>
  <p class="note">One line per player; the thick line is the league average.
  A line sloping down is a player who shot worse at FIBA.</p>
</section>

<section>
  <h2>Per league</h2>
  <h3>Shooting &mdash; percentage points</h3>
  {legend(keys)}
  <div class="card">{forest(f_rows, dom=(-9, 6), unit='pts', pad_r=108)}</div>
  <h3 style="margin-top:30px">Counting &mdash; per 40 minutes</h3>
  <div class="card">{forest(f_rate_rows, dom=(-1.2, 1.2), dec=2, unit='per 40', pad_r=132)}</div>
  <p class="note">Each league against FIBA, not against each other. Hollow
  markers cover zero. Shrunk toward the across-league mean by precision;
  <strong>own weight</strong> is how much is the league's own data.</p>
</section>

<section>
  <h2>By position</h2>
  <h3>Two-point shooting</h3>
  {legend(keys)}
  <div class="card">{pos_shoot}</div>
  <h3 style="margin-top:26px">Defensive rebounds, per 40</h3>
  <div class="card">{pos_reb}</div>
  <p class="note">Pooled, not shrunk, and drawn without intervals &mdash; cells
  run as low as eight players. A breakdown, not a second set of coefficients.
  <strong>The free-throw control fails for NCAA forwards</strong>
  (&minus;8.7 on 14 players), so position splits are suggestive only.</p>
</section>

<section>
  <h2>Who it happened to</h2>
  <h3>NCAA players who dropped most on two-pointers</h3>
  {cards_down}
  <h3 style="margin-top:30px">WNBA players who gained most</h3>
  {cards_up}
  <p class="note">Illustration, not evidence &mdash; the extremes are the
  thinnest samples. The coefficient is the middle of the cloud, not these.</p>
</section>

<section>
  <h2>Method</h2>
  <h3>Two levels</h3>
  <div class="card">{model_diagram()}</div>
  <div class="row2" style="margin-top:18px">
    <div>
      <h4>Variance</h4>
      <div class="eq">shooting&nbsp; p&#772;(1&minus;p&#772;)&nbsp;(1/n<sub>club</sub> + 1/n<sub>FIBA</sub>)</div>
      <div class="eq">rates&nbsp; &lambda;&#772;&nbsp;(1/t<sub>club</sub> + 1/t<sub>FIBA</sub>)</div>
      <p class="note">Both evaluated at the <em>pooled</em> rate, never the
      player's own: an 8-for-8 line has zero variance and would dominate.</p>
    </div>
    <div>
      <h4>Error</h4>
      <div class="eq">SE = &radic;( w&sup2;v + (1&minus;w)&sup2;var<sub>&mu;</sub> )</div>
      <div class="eq">CI = &plusmn;1.96 &times; SE&nbsp;&nbsp;&nbsp;w = &tau;&sup2;/(&tau;&sup2;+v)</div>
      <p class="note">Approximate: treats the two components as independent and
      ignores uncertainty in &tau;&sup2;. With two leagues &tau;&sup2; has one
      degree of freedom and is barely identified &mdash; a third league is what
      fixes that.</p>
    </div>
  </div>
</section>

<section>
  <h2>The control</h2>
  <h3>Free throws should have shown nothing. They showed &minus;3.</h3>
  <p>Nobody guards a free throw: same rim, same distance, no defender. If the
  method were measuring league difficulty, the free-throw coefficient would come
  out near zero. It did not. It came out at
  {ctl_line} &mdash; a drop of about three points in each.</p>
  <p>That cannot be league difficulty. It is a flat cost of playing FIBA at
  all: travel, unfamiliar teammates, a different ball, compressed schedules.
  And because it is common to every league, it sits on every absolute gap
  alike.</p>
  <p><strong>So absolute club&rarr;FIBA gaps are not interpretable as league
  strength. The difference between two leagues is, because the shared offset
  cancels.</strong> On that scale the control passes: every pairwise control
  difference is {ctl_max:.1f} points or less.</p>
  <p class="note">Estimated FIBA environment offset: {100 * off:+.1f} points.
  Worth its own scepticism &mdash; the control's interval spans
  {ctl_span:.0f} points, so it could not have detected an offset difference the
  size of the three-point effect. It bounds the method loosely, not tightly.</p>
</section>

<section>
  <h2>Player level</h2>
  <h3>Every matched player, club rate against FIBA rate</h3>
  {legend(keys)}
  <div class="controls">
    {stat_btns}
  </div>
  <div class="card">{scats}</div>
  <p class="note">Above the dashed line she was better at FIBA, below it
  worse. The biggest movers carry a face; everyone else is a dot. Individual
  gaps run past &plusmn;30 points &mdash; the coefficient is the middle of this
  cloud, not a description of any one player.</p>
</section>

<section>
  <h2>Translator</h2>
  <h3>What is a club season worth in {ref_label} terms?</h3>
  <p>Enter a shooting percentage and the league it was produced in. The
  equivalent is that figure shifted by the league difference, so a season in one
  league can be read on another league's scale.</p>
  <div class="card calc">
    <div class="calc-in">
      <label>Player shoots
        <input type="number" id="cv" value="50" min="0" max="100" step="0.1">
        <span class="unit">%</span>
      </label>
      <label>on
        <select id="cs">{calc_stats}</select>
      </label>
      <label>in the
        <select id="cl">{calc_leagues}</select>
      </label>
    </div>
    <div class="calc-out">
      <div class="co-lab">equivalent in {ref_label} terms</div>
      <div class="co-val" id="cout">&mdash;</div>
      <div class="co-ci" id="cci"></div>
      <div class="co-note" id="cnote"></div>
    </div>
  </div>
  <p class="note">The shift is the league difference, which cancels the FIBA
  environment offset and so makes no assumption about the control. Where the
  interval covers zero the shift is not established and the tool says so.</p>
</section>

<section>
  <h2>Leaderboard</h2>
  <h3>Who gained and who lost most</h3>
  <div class="card">{boards}</div>
  <p class="note">Largest movers on the statistic selected above. Thin FIBA
  samples dominate the extremes &mdash; hover for the makes and attempts.</p>
</section>

<section>
  <h2>Audit</h2>
  <h3>The name match, exposed</h3>
  <p>Club and FIBA records come from different providers, so they are joined on
  normalised name rather than on an id. That is the weakest assumption here, so
  every pair is listed rather than hidden &mdash; position, club and nation
  make an implausible pairing obvious.</p>
  <div class="controls">
    <input type="search" id="q" placeholder="filter by name&hellip;" aria-label="Filter by name">
    <select id="lgf" aria-label="Filter by league">
      <option value="">all leagues</option>
      {league_opts}
    </select>
    <span class="note" id="cnt" style="margin:0"></span>
  </div>
  <div class="tbl-wrap"><table>
    <thead><tr>
      <th>Player</th><th>League</th><th>Nation</th>
      {''.join(f'<th class="num">{esc(s)}</th>' for s in ORDER)}
    </tr></thead>
    <tbody id="tb">{''.join(trows)}</tbody>
  </table></div>
  <p class="note">Each cell reads club rate &rarr; FIBA rate, with the gap in
  brackets. Hover for the underlying makes and attempts. Minimum sample to
  qualify: {co['min_club_att']} club attempts and {co['min_fiba_att']} FIBA
  attempts.</p>
</section>

<section>
  <h2>What this rests on</h2>
  <div class="row2">
    <div>
      <h4>Senior FIBA competitions used</h4>
      <div class="tbl-wrap" style="max-height:300px"><table>
        <thead><tr><th>Competition</th><th class="num">Players</th></tr></thead>
        <tbody>{comp_rows}</tbody>
      </table></div>
      <p class="note">Youth brackets (U16&ndash;U23, 3x3) and University Games
      excluded. Women's basketball throughout.</p>
    </div>
    <div>
      <h4>Known defects, found and handled</h4>
      <ul>
        <li><span class="flag">fixed</span>The club leaderboard silently capped
        responses at the page limit, returning exactly 4,096 NCAA records per
        season. Paging to exhaustion returns over 20,000. Coefficients moved by
        less than half a point, which is a useful robustness check.</li>
        <li><span class="flag">dropped</span>Field goals. The club endpoint's
        <code>fgMade/fgAttempt</code> are not field goals: A'ja Wilson's 2025
        season reads 950/1940 against a true 2PM+3PM of 459/931. The points
        identity closes on the explicit shot fields and not at all on the fg
        ones. The FIBA endpoint is unaffected.</li>
        <li><span class="flag">fixed</span>Inverse-variance weights were
        computed from each player's own observed rate, so an 8-for-8 line gave
        a variance of zero and an exploding weight. Weights now depend on
        sample size alone.</li>
      </ul>
    </div>
  </div>
</section>

<section>
  <h2>Limitations</h2>
  <ul>
    <li><strong>Cell sizes are 39&ndash;89 players.</strong> The three-point
    difference does not clear zero and is not a result.</li>
    <li><strong>Players are matched by name, not id.</strong> See the audit
    table; the pairs are not individually hand-verified.</li>
    <li><strong>Selection.</strong> Players who reach a national team are not a
    random sample of their league, and those who play enough FIBA minutes to
    qualify are a further cut.</li>
    <li><strong>The environment offset rests on one control statistic</strong>,
    with a wide interval. League differences do not depend on it; the adjusted
    per-league figures do.</li>
    <li><strong>Shooting only.</strong> Assists, rebounds and steals are not
    available from the endpoint used.</li>
    <li><strong>Season pairing is coarse</strong> &mdash; club seasons are
    matched to tournaments by year rather than by sequence.</li>
    <li><strong>Intervals are approximate.</strong> The shrunk estimate's
    variance treats its two components as independent and ignores uncertainty
    in the between-league variance.</li>
  </ul>
</section>

<footer>
  Data: Synergy Sports. Raw data is licensed and not redistributed.
  Source: <a href="https://github.com/jordanngo205/fiba-league-translation">github.com/jordanngo205/fiba-league-translation</a>
</footer>
</div>

<script>
// tooltip, shared by every chart
const tip = document.getElementById('tip');
document.addEventListener('mouseover', e => {{
  const t = e.target.closest('[data-tip]');
  if (!t) return;
  tip.textContent = t.getAttribute('data-tip');
  tip.style.opacity = 1;
}});
document.addEventListener('mousemove', e => {{
  if (tip.style.opacity === '0' || !tip.style.opacity) return;
  const r = tip.getBoundingClientRect();
  let x = e.clientX + 14, y = e.clientY + 14;
  if (x + r.width > innerWidth - 8) x = e.clientX - r.width - 14;
  if (y + r.height > innerHeight - 8) y = e.clientY - r.height - 14;
  tip.style.left = x + 'px'; tip.style.top = y + 'px';
}});
document.addEventListener('mouseout', e => {{
  if (e.target.closest('[data-tip]')) tip.style.opacity = 0;
}});

// scatter statistic switch
document.querySelectorAll('[data-scat]').forEach(b => {{
  b.addEventListener('click', () => {{
    const s = b.dataset.scat;
    document.querySelectorAll('[data-scat]').forEach(o =>
      o.setAttribute('aria-pressed', String(o === b)));
    document.querySelectorAll('.scat-wrap').forEach(w =>
      w.hidden = (w.dataset.stat !== s));
  }});
}});

// translator
const CONV = {conv_json};
const REF = {ref_json};
const cv = document.getElementById('cv'), cs = document.getElementById('cs'),
      cl = document.getElementById('cl'), cout = document.getElementById('cout'),
      cci = document.getElementById('cci'), cnote = document.getElementById('cnote');
function calc() {{
  const row = (CONV[cs.value] || {{}})[cl.value];
  const v = parseFloat(cv.value);
  if (!row || isNaN(v)) {{ cout.textContent = '—'; cci.textContent = '';
                           cnote.textContent = ''; return; }}
  const clamp = x => Math.max(0, Math.min(100, x));
  cout.textContent = clamp(v + row.d * 100).toFixed(1) + '%';
  cci.textContent = 'range ' + clamp(v + row.lo * 100).toFixed(1) + '% to ' +
                    clamp(v + row.hi * 100).toFixed(1) + '%';
  const crosses = row.lo <= 0 && row.hi >= 0;
  cnote.textContent = crosses
    ? 'This difference is not distinguishable from zero — treat the shift as unproven.'
    : (row.d * 100).toFixed(1) + ' pt shift from ' + cl.options[cl.selectedIndex].text +
      ' to ' + REF + '.';
  cnote.style.color = crosses ? 'var(--warn-ink)' : 'var(--ink-3)';
}}
[cv, cs, cl].forEach(e => e.addEventListener('input', calc)); calc();

// audit table filters
const q = document.getElementById('q'), lgf = document.getElementById('lgf'),
      cnt = document.getElementById('cnt'),
      rows = [...document.querySelectorAll('#tb tr')];
function filt() {{
  const s = q.value.trim().toLowerCase(), l = lgf.value;
  let n = 0;
  rows.forEach(r => {{
    const ok = (!s || r.dataset.name.includes(s)) &&
               (!l || r.dataset.league === l);
    r.hidden = !ok; if (ok) n++;
  }});
  cnt.textContent = n + ' of ' + rows.length + ' players';
}}
q.addEventListener('input', filt); lgf.addEventListener('change', filt); filt();
</script>
</body>
</html>'''

    DOCS.mkdir(parents=True, exist_ok=True)
    out = DOCS / 'index.html'
    out.write_text(html)
    print(f'wrote {out}  ({len(html) / 1024:.0f} KB)')
    print(f'  {len(f_rows)} coefficient rows, {len(trows)} audited players, '
          f'{len(comps)} competitions')


if __name__ == '__main__':
    main()
