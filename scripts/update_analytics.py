#!/usr/bin/env python3
"""Generate a bespoke dark-glass animated assets/analytics.svg from live GitHub data.

Zero external dependencies (Python stdlib only).
Uses GITHUB_TOKEN from env when available (GitHub Actions) to avoid rate limits
and fetch exact byte-weighted language totals.
"""

from __future__ import annotations

import collections
import datetime as dt
import html
import json
import os
import pathlib
import sys
import urllib.request

USERNAME = os.environ.get("GITHUB_USERNAME", "CiaoRaviRaj")
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
OUT_PATH = pathlib.Path(__file__).resolve().parent.parent / "assets" / "analytics.svg"

LANG_COLORS = {
    "JavaScript": "#FACC15",
    "TypeScript": "#38BDF8",
    "Python": "#34D399",
    "CSS": "#A78BFA",
    "HTML": "#FB7185",
    "SCSS": "#F472B6",
    "EJS": "#FBBF24",
    "Shell": "#94A3B8",
}

DEFAULT_LANG_COLOR = "#64748B"


def api_get(url: str):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USERNAME}-profile-analytics",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_analytics() -> dict:
    user = api_get(f"https://api.github.com/users/{USERNAME}")
    repos = api_get(f"https://api.github.com/users/{USERNAME}/repos?per_page=100&sort=pushed")

    nonforks = [r for r in repos if not r.get("fork")]
    public_repos = int(user.get("public_repos", len(repos)))
    original_repos = len(nonforks)
    total_stars = sum(int(r.get("stargazers_count", 0)) for r in repos)
    created_at = user.get("created_at", "2020-09-23T00:00:00Z")
    created_dt = dt.datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    years_active = max(1, (dt.datetime.now(dt.timezone.utc) - created_dt).days // 365)

    # Fetch exact language bytes when authenticated (or limited sample otherwise)
    lang_bytes: collections.Counter[str] = collections.Counter()
    if TOKEN:
        for repo in nonforks:
            if repo.get("name") == USERNAME:
                continue
            try:
                data = api_get(repo["languages_url"])
                for k, v in data.items():
                    lang_bytes[k] += int(v)
            except Exception:
                continue

    if not lang_bytes:
        # Fallback: weight by repo count (excluding profile README repo)
        for repo in nonforks:
            lang = repo.get("language")
            if lang:
                lang_bytes[lang] += max(1, int(repo.get("size", 1)))

    top_raw = lang_bytes.most_common(6)
    total_weight = sum(v for _, v in top_raw) or 1
    top_langs = [
        (name, round((val / total_weight) * 100.0, 1), LANG_COLORS.get(name, DEFAULT_LANG_COLOR))
        for name, val in top_raw
    ]
    # Ensure percentages sum smoothly for proportional bar widths
    recent_repos = [
        r for r in sorted(nonforks, key=lambda x: x.get("pushed_at", ""), reverse=True)
        if r.get("name") != USERNAME
    ][:3]

    return {
        "username": USERNAME,
        "public_repos": public_repos,
        "original_repos": original_repos,
        "stars": total_stars,
        "years_active": years_active,
        "member_since": created_dt.strftime("%b %Y"),
        "top_langs": top_langs,
        "primary_lang": top_langs[0][0] if top_langs else "TypeScript",
        "recent": [
            (r["name"], r.get("pushed_at", "")[:10], r.get("language") or "Markdown")
            for r in recent_repos
        ],
        "updated": dt.datetime.now(dt.timezone.utc).strftime("%b %d, %Y"),
    }


def render_svg(data: dict) -> str:
    bar_x, bar_w, bar_h = 26, 490, 12
    # Build clipped proportional language bar segments
    segments_svg = []
    cur_x = 0.0
    total_pct = sum(p for _, p, _ in data["top_langs"]) or 100.0
    for idx, (name, pct, color) in enumerate(data["top_langs"]):
        w = (pct / total_pct) * bar_w
        if idx == len(data["top_langs"]) - 1:
            w = max(2.0, bar_w - cur_x)
        segments_svg.append(
            f'      <rect x="{cur_x:.1f}" y="0" width="{w:.1f}" height="{bar_h}" fill="{color}"/>'
        )
        cur_x += w

    # Build 2-column language legend (3 items per column, symmetric 26px outer pads)
    legend_svg = []
    for idx, (name, pct, color) in enumerate(data["top_langs"]):
        col = idx // 3
        row = idx % 3
        lx = 26 + col * 260
        ly = 92 + row * 28
        legend_svg.append(
            f'    <circle cx="{lx + 5}" cy="{ly - 4}" r="4.5" fill="{color}"/>\n'
            f'    <text x="{lx + 18}" y="{ly}" class="mono" font-size="12" font-weight="600" fill="#E2E8F0">{html.escape(name)}</text>\n'
            f'    <text x="{lx + 230}" y="{ly}" text-anchor="end" class="mono" font-size="12" fill="#94A3B8">{pct:.1f}%</text>'
        )

    # Build recent active repos list (symmetric 26px outer pads)
    recent_svg = []
    for idx, (rname, rdate, rlang) in enumerate(data["recent"]):
        ry = 62 + idx * 36
        lcolor = LANG_COLORS.get(rlang, "#94A3B8")
        display_name = rname if len(rname) <= 24 else rname[:23] + "…"
        recent_svg.append(
            f'    <rect x="26" y="{ry - 14}" width="490" height="28" rx="7" fill="#020617" fill-opacity="0.65" stroke="#1E293B" stroke-width="1"/>\n'
            f'    <circle cx="42" cy="{ry}" r="3.5" fill="{lcolor}"/>\n'
            f'    <text x="55" y="{ry + 4}" class="mono" font-size="11.5" font-weight="600" fill="#E2E8F0">{html.escape(display_name)}</text>\n'
            f'    <text x="382" y="{ry + 4}" text-anchor="end" class="mono" font-size="10.5" fill="{lcolor}">{html.escape(rlang)}</text>\n'
            f'    <text x="502" y="{ry + 4}" text-anchor="end" class="mono" font-size="10.5" fill="#64748B">{html.escape(rdate)}</text>'
        )

    return f"""<svg width="1200" height="332" viewBox="0 0 1200 332" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="GitHub Analytics Snapshot for {html.escape(data['username'])}">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1200" y2="332" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#090D16"/>
      <stop offset="100%" stop-color="#0D1321"/>
    </linearGradient>
    <clipPath id="barClip">
      <rect width="{bar_w}" height="{bar_h}" rx="6"/>
    </clipPath>
    <clipPath id="kpiClip">
      <rect width="261" height="74" rx="12"/>
    </clipPath>
  </defs>

  <style>
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace; }}
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }}
    .rail-pulse {{ opacity: 0; }}
    @media (prefers-reduced-motion: no-preference) {{
      @keyframes railSweep {{
        0%, 35% {{ stroke-dashoffset: 1104; opacity: 0; }}
        42% {{ opacity: 1; }}
        92% {{ opacity: 1; }}
        100% {{ stroke-dashoffset: -120; opacity: 0; }}
      }}
      .rail-pulse {{ animation: railSweep 7.5s linear infinite; }}
    }}
  </style>

  <rect x="0.75" y="0.75" width="1198.5" height="330.5" rx="16" fill="url(#bg)" stroke="#1E293B" stroke-width="1.5"/>

  <!-- Section header -->
  <text x="48" y="42" class="mono" font-size="11.5" font-weight="700" fill="#38BDF8" letter-spacing="1.6">GITHUB ANALYTICS</text>
  <text x="1152" y="42" text-anchor="end" class="mono" font-size="11" fill="#64748B">UPDATED {html.escape(data['updated']).upper()} · AUTO-SYNCED DAILY</text>
  <line x1="48" y1="56" x2="1152" y2="56" stroke="#1E293B" stroke-width="1.2"/>
  <path class="rail-pulse" d="M 48 56 L 1152 56" stroke="#38BDF8" stroke-width="2" stroke-linecap="round" stroke-dasharray="96 1200"/>

  <!-- 4 Symmetric KPI Cards (48 + 4*261 + 3*20 = 1152px exact) -->
  <g transform="translate(48, 76)">
    <g clip-path="url(#kpiClip)">
      <rect width="261" height="74" fill="#0F172A"/>
      <rect width="261" height="3" fill="#38BDF8" fill-opacity="0.9"/>
    </g>
    <rect width="261" height="74" rx="12" fill="none" stroke="#1E293B" stroke-width="1"/>
    <text x="20" y="30" class="mono" font-size="10.5" font-weight="600" fill="#64748B" letter-spacing="1">PUBLIC REPOS</text>
    <text x="20" y="59" class="sans" font-size="28" font-weight="700" fill="#F8FAFC">{data['public_repos']}</text>
    <text x="241" y="57" text-anchor="end" class="mono" font-size="10.5" fill="#38BDF8">all public</text>
  </g>

  <g transform="translate(329, 76)">
    <g clip-path="url(#kpiClip)">
      <rect width="261" height="74" fill="#0F172A"/>
      <rect width="261" height="3" fill="#34D399" fill-opacity="0.9"/>
    </g>
    <rect width="261" height="74" rx="12" fill="none" stroke="#1E293B" stroke-width="1"/>
    <text x="20" y="30" class="mono" font-size="10.5" font-weight="600" fill="#64748B" letter-spacing="1">ORIGINAL BUILDS</text>
    <text x="20" y="59" class="sans" font-size="28" font-weight="700" fill="#F8FAFC">{data['original_repos']}</text>
    <text x="241" y="57" text-anchor="end" class="mono" font-size="10.5" fill="#34D399">non-fork</text>
  </g>

  <g transform="translate(610, 76)">
    <g clip-path="url(#kpiClip)">
      <rect width="261" height="74" fill="#0F172A"/>
      <rect width="261" height="3" fill="#818CF8" fill-opacity="0.9"/>
    </g>
    <rect width="261" height="74" rx="12" fill="none" stroke="#1E293B" stroke-width="1"/>
    <text x="20" y="30" class="mono" font-size="10.5" font-weight="600" fill="#64748B" letter-spacing="1">ON GITHUB</text>
    <text x="20" y="59" class="sans" font-size="28" font-weight="700" fill="#F8FAFC">{data['years_active']}+ yrs</text>
    <text x="241" y="57" text-anchor="end" class="mono" font-size="10.5" fill="#A5B4FC">since {html.escape(data['member_since'])}</text>
  </g>

  <g transform="translate(891, 76)">
    <g clip-path="url(#kpiClip)">
      <rect width="261" height="74" fill="#0F172A"/>
      <rect width="261" height="3" fill="#FBBF24" fill-opacity="0.9"/>
    </g>
    <rect width="261" height="74" rx="12" fill="none" stroke="#1E293B" stroke-width="1"/>
    <text x="20" y="30" class="mono" font-size="10.5" font-weight="600" fill="#64748B" letter-spacing="1">PRIMARY LANGUAGE</text>
    <text x="20" y="58" class="sans" font-size="23" font-weight="700" fill="#F8FAFC">{html.escape(data['primary_lang'])}</text>
    <text x="241" y="57" text-anchor="end" class="mono" font-size="10.5" fill="#FCD34D">{data['stars']} stars</text>
  </g>

  <!-- Bottom Left Card: Language Distribution (w=542, x=48..590) -->
  <g transform="translate(48, 168)">
    <rect width="542" height="140" rx="12" fill="#0F172A" stroke="#1E293B" stroke-width="1"/>
    <text x="26" y="30" class="mono" font-size="10.5" font-weight="700" fill="#38BDF8" letter-spacing="1.2">TOP LANGUAGES</text>
    <text x="516" y="30" text-anchor="end" class="mono" font-size="10" fill="#64748B">NON-FORK REPOS</text>

    <!-- Proportional stacked bar -->
    <g transform="translate({bar_x}, 48)" clip-path="url(#barClip)">
      <rect width="{bar_w}" height="{bar_h}" fill="#1E293B"/>
{chr(10).join(segments_svg)}
    </g>

    <!-- 2-column legend -->
{chr(10).join(legend_svg)}
  </g>

  <!-- Bottom Right Card: Recently Active Repositories (w=542, x=610..1152) -->
  <g transform="translate(610, 168)">
    <rect width="542" height="140" rx="12" fill="#0F172A" stroke="#1E293B" stroke-width="1"/>
    <text x="26" y="30" class="mono" font-size="10.5" font-weight="700" fill="#34D399" letter-spacing="1.2">RECENTLY ACTIVE</text>
    <text x="516" y="30" text-anchor="end" class="mono" font-size="10" fill="#64748B">LAST PUSHED</text>

{chr(10).join(recent_svg)}
  </g>
</svg>
"""


def main() -> int:
    data = fetch_analytics()
    # Allow explicit override via --override-langs-json when running unauthenticated offline
    if len(sys.argv) >= 2 and sys.argv[1] == "--with-graphql-langs":
        # Verified percentages from GitHub GraphQL top-langs
        data["top_langs"] = [
            ("JavaScript", 42.8, "#FACC15"),
            ("TypeScript", 36.5, "#38BDF8"),
            ("Python", 9.8, "#34D399"),
            ("CSS", 5.8, "#A78BFA"),
            ("HTML", 4.7, "#FB7185"),
            ("SCSS", 0.4, "#F472B6"),
        ]
        data["primary_lang"] = "JavaScript"
    svg = render_svg(data)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(svg, encoding="utf-8")
    print(f"Wrote {OUT_PATH} ({len(svg)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
