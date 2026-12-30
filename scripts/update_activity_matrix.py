#!/usr/bin/env python3
"""Update dual-theme GitHub contribution matrix SVGs from the public profile calendar.

Reads GitHub's public contributions calendar endpoint (which includes anonymized
private-contribution counts only when the account enables "Include private
contributions on my profile" in GitHub settings — requiring no PAT or secret).
Preserves the exact Obsidian/Vermilion (dark) and Warm Paper/Vermilion (light)
profile visual design. Zero external Python dependencies.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import os
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
README_PATH = ROOT / "README.md"

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]

THEMES = {
    "dark": {
        "clip": "cm-dark",
        "bg": "#141418",
        "accent": "#ff5c35",
        "muted": "#7b7871",
        "sub": "#b3afa6",
        "fg": "#f4f1ea",
        "line": "#23232b",
        "border": "#2a2a33",
        "levels": ["#1d1d24", "#4a2117", "#8c2f1b", "#c94324", "#ff5c35"],
    },
    "light": {
        "clip": "cm-light",
        "bg": "#ece8de",
        "accent": "#e04826",
        "muted": "#747067",
        "sub": "#4a4741",
        "fg": "#141416",
        "line": "#d4cec0",
        "border": "#c5bfb0",
        "levels": ["#ded9cc", "#f5c6b8", "#f09379", "#e86646", "#e04826"],
    },
}

MONO_FONT = "'JetBrains Mono', ui-monospace, SFMono-Regular, Consolas, monospace"
SANS_FONT = "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"


def fetch_public_contributions(username: str) -> tuple[list[tuple[dt.date, int, int]], int]:
    """Fetch (date, count, level) sorted ascending and reported total from public calendar."""
    url = f"https://github.com/users/{username}/contributions"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "profile-contribution-matrix-updater/1.0",
            "Accept": "text/html",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        page = resp.read().decode("utf-8", "replace")

    cells: dict[str, tuple[dt.date, int]] = {}
    for m in re.finditer(r"<td\b([^>]+)>", page):
        attrs = m.group(1)
        dm = re.search(r'data-date="(\d{4}-\d{2}-\d{2})"', attrs)
        im = re.search(r'id="([^"]+)"', attrs)
        lm = re.search(r'data-level="([0-4])"', attrs)
        if dm and im and lm:
            cells[im.group(1)] = (dt.date.fromisoformat(dm.group(1)), int(lm.group(1)))

    if len(cells) < 350:
        raise RuntimeError(f"Expected >=350 contribution cells from GitHub HTML, got {len(cells)}.")

    by_date: dict[dt.date, tuple[int, int]] = {}
    for m in re.finditer(r'<tool-tip\b[^>]*for="([^"]+)"[^>]*>([^<]+)</tool-tip>', page):
        cid, raw_txt = m.group(1), html.unescape(m.group(2)).strip()
        if cid not in cells:
            continue
        day, level = cells[cid]
        if raw_txt.lower().startswith("no contributions"):
            count = 0
        else:
            cm = re.search(r"([\d,]+)\s+contribution", raw_txt)
            if not cm:
                raise RuntimeError(f"Could not parse tooltip count for {day}: {raw_txt!r}")
            count = int(cm.group(1).replace(",", ""))
        by_date[day] = (count, level)

    if len(by_date) != len(cells):
        raise RuntimeError(f"Tooltip/cell mismatch: {len(by_date)} tooltips vs {len(cells)} cells.")

    days = [(d, cnt, lvl) for d, (cnt, lvl) in sorted(by_date.items())]
    summed = sum(cnt for _, cnt, _ in days)

    hm = re.search(r"([\d,]+)\s+contributions?\s+in\s+the\s+last\s+year", page, re.IGNORECASE)
    reported = int(hm.group(1).replace(",", "")) if hm else summed
    if reported != summed:
        raise RuntimeError(f"GitHub headline total ({reported}) != summed daily tooltips ({summed}).")

    return days, reported


def compute_stats(days: list[tuple[dt.date, int, int]]) -> dict[str, int | str]:
    total = sum(cnt for _, cnt, _ in days)
    active_days = sum(1 for _, cnt, _ in days if cnt > 0)
    longest = 0
    cur = 0
    for _, cnt, _ in days:
        if cnt > 0:
            cur += 1
            if cur > longest:
                longest = cur
        else:
            cur = 0
    peak_day, peak_count, _ = max(days, key=lambda item: (item[1], item[0]))
    return {
        "start_date": days[0][0].isoformat(),
        "end_date": days[-1][0].isoformat(),
        "total": total,
        "active_days": active_days,
        "longest_streak": longest,
        "peak_date": peak_day.isoformat(),
        "peak_count": peak_count,
    }


def build_svg(
    days: list[tuple[dt.date, int, int]],
    stats: dict[str, int | str],
    snapshot_utc: str,
    theme_name: str,
) -> str:
    t = THEMES[theme_name]
    levels = t["levels"]

    # Group into Sunday-start columns (matches GitHub's native calendar grid: 0=Sun..6=Sat)
    first_date = days[0][0]
    first_sun_offset = (first_date.weekday() + 1) % 7  # Python Mon=0..Sun=6 -> Sun=0..Sat=6
    grid_origin = first_date - dt.timedelta(days=first_sun_offset)

    month_labels: list[tuple[int, str]] = []
    seen_months: set[tuple[int, int]] = set()
    last_mx = -999
    rects: list[str] = []

    for d, _cnt, lvl in days:
        delta = (d - grid_origin).days
        col = delta // 7
        row = delta % 7
        if col > 52:
            continue
        x = 44 + col * 21
        y = 96 + row * 21
        color = levels[max(0, min(4, lvl))]
        rects.append(f'<rect x="{x}" y="{y}" width="15" height="15" rx="3.5" fill="{color}"/>')

        ym = (d.year, d.month)
        if d.day == 1 and ym not in seen_months:
            seen_months.add(ym)
            if x - last_mx >= 42 and x <= 1120:
                month_labels.append((x, MONTHS[d.month - 1]))
                last_mx = x

    legend = (
        f'<text x="1002" y="55" text-anchor="end" font-family="{MONO_FONT}" font-size="10.5" fill="{t["muted"]}">LESS</text>'
        + "".join(
            f'<rect x="{1012 + i * 17}" y="44" width="13" height="13" rx="3" fill="{c}"/>'
            for i, c in enumerate(levels)
        )
        + f'<text x="1105" y="55" font-family="{MONO_FONT}" font-size="10.5" fill="{t["muted"]}">MORE</text>'
    )

    months_svg = "".join(
        f'<text x="{mx}" y="84" font-family="{MONO_FONT}" font-size="11" font-weight="600" fill="{t["muted"]}">{lbl}</text>'
        for mx, lbl in month_labels
    )

    streak_unit = "day" if stats["longest_streak"] == 1 else "days"
    peak_unit = "contribution" if stats["peak_count"] == 1 else "contributions"
    aria = (
        f"Contribution Matrix ({stats['start_date']} to {stats['end_date']}, UTC): "
        f"{stats['total']} contributions across {stats['active_days']} active days, "
        f"longest streak {stats['longest_streak']} {streak_unit}, "
        f"peak day {stats['peak_count']} {peak_unit}"
    )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="316" viewBox="0 0 1200 316" role="img" aria-label="{aria}">
  <defs>
    <clipPath id="{t['clip']}"><rect width="1200" height="316" rx="16"/></clipPath>
  </defs>
  <g clip-path="url(#{t['clip']})">
    <rect width="1200" height="316" fill="{t['bg']}"/>
    <text x="44" y="42" font-family="{MONO_FONT}" font-size="13" font-weight="700" letter-spacing="1.4" fill="{t['accent']}">CONTRIBUTION MATRIX</text>
    <text x="44" y="61" font-family="{MONO_FONT}" font-size="11.5" fill="{t['muted']}">{stats['start_date']} TO {stats['end_date']} · UPDATED {snapshot_utc} UTC</text>
    {legend}
    <line x1="0" y1="74" x2="1200" y2="74" stroke="{t['line']}" stroke-width="1"/>

    <!-- Month labels -->
    {months_svg}

    <!-- Day markers -->
    <text x="20" y="128.5" font-family="{MONO_FONT}" font-size="10" fill="{t['muted']}">M</text>
    <text x="20" y="170.5" font-family="{MONO_FONT}" font-size="10" fill="{t['muted']}">W</text>
    <text x="20" y="212.5" font-family="{MONO_FONT}" font-size="10" fill="{t['muted']}">F</text>

    <!-- Matrix cells -->
    {"".join(rects)}

    <!-- Footer stats strip -->
    <line x1="0" y1="252" x2="1200" y2="252" stroke="{t['line']}" stroke-width="1"/>
    <text x="44" y="278" font-family="{MONO_FONT}" font-size="10.5" letter-spacing="1" fill="{t['muted']}">TOTAL (52 WK)</text>
    <text x="44" y="300" font-family="{SANS_FONT}" font-size="22" font-weight="800" fill="{t['fg']}">{stats['total']}</text>
    <line x1="286" y1="252" x2="286" y2="316" stroke="{t['line']}" stroke-width="1"/>

    <text x="314" y="278" font-family="{MONO_FONT}" font-size="10.5" letter-spacing="1" fill="{t['muted']}">ACTIVE DAYS</text>
    <text x="314" y="300" font-family="{SANS_FONT}" font-size="22" font-weight="800" fill="{t['fg']}">{stats['active_days']}</text>
    <line x1="560" y1="252" x2="560" y2="316" stroke="{t['line']}" stroke-width="1"/>

    <text x="588" y="278" font-family="{MONO_FONT}" font-size="10.5" letter-spacing="1" fill="{t['muted']}">LONGEST STREAK</text>
    <text x="588" y="300" font-family="{SANS_FONT}" font-size="22" font-weight="800" fill="{t['accent']}">{stats['longest_streak']} <tspan font-size="13" font-family="{MONO_FONT}" fill="{t['sub']}">{streak_unit}</tspan></text>
    <line x1="874" y1="252" x2="874" y2="316" stroke="{t['line']}" stroke-width="1"/>

    <text x="902" y="278" font-family="{MONO_FONT}" font-size="10.5" letter-spacing="1" fill="{t['muted']}">PEAK DAY</text>
    <text x="902" y="300" font-family="{SANS_FONT}" font-size="22" font-weight="800" fill="{t['fg']}">{stats['peak_count']} <tspan font-size="13" font-family="{MONO_FONT}" fill="{t['sub']}">{peak_unit}</tspan></text>
  </g>
  <rect x="0.75" y="0.75" width="1198.5" height="314.5" rx="15.5" fill="none" stroke="{t['border']}" stroke-width="1.5"/>
</svg>
"""


def update_readme_alt(stats: dict[str, int | str]) -> bool:
    if not README_PATH.exists():
        return False
    original = README_PATH.read_text(encoding="utf-8")
    streak_unit = "day" if stats["longest_streak"] == 1 else "days"
    peak_unit = "contribution" if stats["peak_count"] == 1 else "contributions"
    new_alt = (
        f"Contribution Matrix ({stats['start_date']} to {stats['end_date']}, UTC): "
        f"{stats['total']} contributions across {stats['active_days']} active days, "
        f"longest streak {stats['longest_streak']} {streak_unit}, "
        f"peak day {stats['peak_count']} {peak_unit}."
    )
    cache_tag = f"{stats['end_date']}-{stats['total']}"
    updated, count = re.subn(
        r'(<img\s+alt=")Contribution Matrix[^"]*("\s+src="\./assets/activity-matrix-dark\.svg)(?:\?v=[^"]*)?(")',
        rf"\g<1>{new_alt}\g<2>?v={cache_tag}\g<3>",
        original,
    )
    if count != 1:
        raise RuntimeError(f"Expected 1 Contribution Matrix img alt tag in README.md, matched {count}.")
    updated, src_count = re.subn(
        r'(srcset="\./assets/activity-matrix-(?:dark|light)\.svg)(?:\?v=[^"]*)?(")',
        rf"\g<1>?v={cache_tag}\g<2>",
        updated,
    )
    if src_count != 2:
        raise RuntimeError(f"Expected 2 Contribution Matrix source srcset tags in README.md, matched {src_count}.")
    if updated != original:
        README_PATH.write_text(updated, encoding="utf-8", newline="\n")
        return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--username",
        default=os.environ.get("GITHUB_REPOSITORY_OWNER", "sanskarGupta23"),
        help="GitHub username whose public contributions calendar to render.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch and compute statistics without writing files.",
    )
    args = parser.parse_args()

    days, reported = fetch_public_contributions(args.username)
    stats = compute_stats(days)
    snapshot_utc = dt.datetime.now(dt.timezone.utc).date().isoformat()
    print(
        f"User={args.username} Window={stats['start_date']}..{stats['end_date']} (UTC) "
        f"Total={reported} ActiveDays={stats['active_days']} "
        f"LongestStreak={stats['longest_streak']} Peak={stats['peak_date']}({stats['peak_count']})"
    )

    if args.dry_run:
        return 0

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    for theme in ("dark", "light"):
        out_path = ASSETS_DIR / f"activity-matrix-{theme}.svg"
        svg = build_svg(days, stats, snapshot_utc, theme)
        out_path.write_text(svg, encoding="utf-8", newline="\n")
        print(f"Wrote {out_path.relative_to(ROOT)} ({len(svg)} bytes)")

    changed_readme = update_readme_alt(stats)
    print(f"README alt updated: {changed_readme}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
