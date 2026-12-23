#!/usr/bin/env python3
"""Generate a bespoke dark-glass animated assets/analytics.svg from live GitHub data.

Zero external dependencies (Python stdlib only).

Secrets (optional, read from env — never logged or embedded in output):
- GITHUB_TOKEN       : Default GitHub Actions token (public repo/language metadata).
- METRICS_TOKEN      : Classic PAT (read:user) for the primary account's aggregate
                       public + private contribution counts.
- WORK_GITHUB_TOKEN  : Classic PAT (read:user) for a secondary GitHub account whose
                       aggregate contribution counts are merged into the same unified
                       totals (no separate section, no private repo/org/email names).
"""

from __future__ import annotations

import calendar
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
METRICS_TOKEN = os.environ.get("METRICS_TOKEN", "").strip()
WORK_GITHUB_TOKEN = os.environ.get("WORK_GITHUB_TOKEN", "").strip()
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

VIEWER_CONTRIBUTIONS_QUERY = """
query {
  viewer {
    contributionsCollection {
      totalCommitContributions
      restrictedContributionsCount
      totalPullRequestContributions
      totalPullRequestReviewContributions
      contributionCalendar {
        totalContributions
      }
    }
  }
}
"""


def api_get(url: str, token: str = ""):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USERNAME}-profile-analytics",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def graphql_post(query: str, token: str) -> dict:
    payload = json.dumps({"query": query}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": f"{USERNAME}-profile-analytics",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("errors"):
        raise RuntimeError("GraphQL query returned errors")
    return data.get("data", {})


def trailing_12_months(now: dt.datetime | None = None) -> list[tuple[int, int, str, str, str]]:
    """Return trailing 12 calendar months as (year, month, label, start_iso, end_iso)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    y, m = now.year, now.month
    months: list[tuple[int, int, str, str, str]] = []
    for _ in range(12):
        last_day = calendar.monthrange(y, m)[1]
        label = dt.date(y, m, 1).strftime("%b")
        start_iso = f"{y:04d}-{m:02d}-01T00:00:00Z"
        end_iso = f"{y:04d}-{m:02d}-{last_day:02d}T23:59:59Z"
        months.append((y, m, label, start_iso, end_iso))
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    months.reverse()
    return months


def build_monthly_alias_query(months: list[tuple[int, int, str, str, str]]) -> str:
    blocks = []
    for idx, (_, _, _, start_iso, end_iso) in enumerate(months):
        blocks.append(
            f'    m{idx}: contributionsCollection(from: "{start_iso}", to: "{end_iso}") {{\n'
            f"      totalCommitContributions\n"
            f"      restrictedContributionsCount\n"
            f"      totalPullRequestContributions\n"
            f"      totalPullRequestReviewContributions\n"
            f"      contributionCalendar {{ totalContributions }}\n"
            f"    }}"
        )
    return "query {\n  viewer {\n" + "\n".join(blocks) + "\n  }\n}"


def fetch_account_summary_and_months(
    token: str,
    months: list[tuple[int, int, str, str, str]],
) -> tuple[dict, list[dict]] | None:
    if not token:
        return None
    try:
        # 1. Exact trailing-365-day totals
        res_total = graphql_post(VIEWER_CONTRIBUTIONS_QUERY, token)
        cc = res_total["viewer"]["contributionsCollection"]
        summary = {
            "contributions": int(cc.get("contributionCalendar", {}).get("totalContributions", 0)),
            "commits": int(cc.get("totalCommitContributions", 0)) + int(cc.get("restrictedContributionsCount", 0)),
            "prs_and_reviews": int(cc.get("totalPullRequestContributions", 0))
            + int(cc.get("totalPullRequestReviewContributions", 0)),
        }

        # 2. All 12 calendar months in ONE aliased GraphQL request
        res_months = graphql_post(build_monthly_alias_query(months), token)
        viewer = res_months["viewer"]
        monthly: list[dict] = []
        for idx, (yr, mo, label, _, _) in enumerate(months):
            mdata = viewer.get(f"m{idx}", {})
            monthly.append(
                {
                    "year": yr,
                    "month": mo,
                    "label": label,
                    "contributions": int(mdata.get("contributionCalendar", {}).get("totalContributions", 0)),
                    "commits": int(mdata.get("totalCommitContributions", 0))
                    + int(mdata.get("restrictedContributionsCount", 0)),
                    "prs_and_reviews": int(mdata.get("totalPullRequestContributions", 0))
                    + int(mdata.get("totalPullRequestReviewContributions", 0)),
                }
            )
        return summary, monthly
    except Exception as exc:
        print(f"warning: failed viewer GraphQL fetch ({type(exc).__name__})", file=sys.stderr)
        return None


def fetch_merged_contributions() -> tuple[dict | None, list[dict]]:
    """Merge anonymized aggregate totals and trailing 12-month series across configured tokens."""
    active_tokens = [t for t in (METRICS_TOKEN, WORK_GITHUB_TOKEN) if t]
    if not active_tokens:
        return None, []

    months = trailing_12_months()
    results = [r for t in active_tokens if (r := fetch_account_summary_and_months(t, months))]
    if not results:
        return None, []

    merged = {
        "contributions": sum(s["contributions"] for s, _ in results),
        "commits": sum(s["commits"] for s, _ in results),
        "prs_and_reviews": sum(s["prs_and_reviews"] for s, _ in results),
    }

    merged_months: list[dict] = []
    for idx, (yr, mo, label, _, _) in enumerate(months):
        merged_months.append(
            {
                "year": yr,
                "month": mo,
                "label": label,
                "contributions": sum(m[idx]["contributions"] for _, m in results),
                "commits": sum(m[idx]["commits"] for _, m in results),
                "prs_and_reviews": sum(m[idx]["prs_and_reviews"] for _, m in results),
            }
        )

    return merged, merged_months


def fetch_all_repos() -> list[dict]:
    repos: list[dict] = []
    page = 1
    while True:
        batch = api_get(
            f"https://api.github.com/users/{USERNAME}/repos?per_page=100&sort=pushed&page={page}",
            token=TOKEN,
        )
        if not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return repos


def fetch_analytics(
    langs_override: list[tuple[str, float, str]] | None = None,
    merged_override: dict | None = None,
    monthly_override: list[dict] | None = None,
) -> dict:
    user = api_get(f"https://api.github.com/users/{USERNAME}", token=TOKEN)
    repos = fetch_all_repos()

    nonforks = [r for r in repos if not r.get("fork")]
    code_repos = [r for r in nonforks if r.get("name") != USERNAME]
    public_repos = int(user.get("public_repos", len(repos)))
    original_repos = len(nonforks)
    created_at = user.get("created_at", "2020-09-23T00:00:00Z")
    created_dt = dt.datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    years_active = max(1, (dt.datetime.now(dt.timezone.utc) - created_dt).days // 365)

    top_langs: list[tuple[str, float, str]] = []
    if langs_override:
        top_langs = langs_override
    else:
        lang_bytes: collections.Counter[str] = collections.Counter()
        if TOKEN:
            for repo in code_repos:
                try:
                    data = api_get(repo["languages_url"], token=TOKEN)
                    for k, v in data.items():
                        lang_bytes[k] += int(v)
                except Exception as exc:
                    print(f"warning: failed languages fetch for {repo.get('name')}: {exc}", file=sys.stderr)

        if not lang_bytes:
            for repo in code_repos:
                lang = repo.get("language")
                if lang:
                    lang_bytes[lang] += max(1, int(repo.get("size", 1)))

        top_raw = lang_bytes.most_common(6)
        total_weight = sum(v for _, v in top_raw) or 1
        top_langs = [
            (name, round((val / total_weight) * 100.0, 1), LANG_COLORS.get(name, DEFAULT_LANG_COLOR))
            for name, val in top_raw
        ]

    recent_repos = sorted(code_repos, key=lambda x: x.get("pushed_at", ""), reverse=True)[:1]
    last_push_iso = recent_repos[0].get("pushed_at", "")[:10] if recent_repos else ""
    last_push_label = (
        dt.date.fromisoformat(last_push_iso).strftime("%b %d, %Y").upper() if last_push_iso else "RECENT"
    )

    if merged_override is not None and monthly_override is not None:
        merged_contribs, monthly_series = merged_override, monthly_override
    else:
        merged_contribs, monthly_series = fetch_merged_contributions()

    return {
        "username": USERNAME,
        "public_repos": public_repos,
        "original_repos": original_repos,
        "years_active": years_active,
        "member_since": created_dt.strftime("%b %Y"),
        "top_langs": top_langs,
        "primary_lang": top_langs[0][0] if top_langs else "N/A",
        "primary_pct": top_langs[0][1] if top_langs else 0.0,
        "last_push_label": last_push_label,
        "merged_contribs": merged_contribs,
        "monthly_series": monthly_series,
    }


def compute_bar_widths(top_langs: list[tuple[str, float, str]], bar_w: float, min_w: float = 6.0) -> list[float]:
    if not top_langs:
        return []
    total_pct = sum(p for _, p, _ in top_langs) or 100.0
    widths = [(p / total_pct) * bar_w for _, p, _ in top_langs]
    deficit = 0.0
    for i, w in enumerate(widths):
        if w < min_w:
            deficit += min_w - w
            widths[i] = min_w
    if deficit > 0:
        largest_i = max(range(len(widths)), key=lambda i: widths[i])
        widths[largest_i] = max(min_w, widths[largest_i] - deficit)
    return widths


def format_count(n: int) -> str:
    return f"{n:,}"


def render_kpi_cards(data: dict) -> str:
    primary_sub = f'{data["primary_pct"]:.1f}% share' if data["top_langs"] else "n/a"
    mc = data.get("merged_contribs")

    if mc:
        cards = [
            ("CONTRIBUTIONS", format_count(mc["contributions"]), "last 12 months", "#38BDF8", "28"),
            ("COMMITS", format_count(mc["commits"]), "all repos", "#34D399", "28"),
            ("PRs & REVIEWS", format_count(mc["prs_and_reviews"]), "last 12 months", "#818CF8", "28"),
            ("PRIMARY LANGUAGE", data["primary_lang"], primary_sub, "#FBBF24", "22"),
        ]
    else:
        cards = [
            ("PUBLIC REPOS", str(data["public_repos"]), "all public", "#38BDF8", "28"),
            ("ORIGINAL BUILDS", str(data["original_repos"]), "non-fork", "#34D399", "28"),
            ("ON GITHUB", f'{data["years_active"]}+ yrs', f'since {data["member_since"]}', "#818CF8", "28"),
            ("PRIMARY LANGUAGE", data["primary_lang"], primary_sub, "#FBBF24", "22"),
        ]

    sub_colors = ["#38BDF8", "#34D399", "#A5B4FC", "#FCD34D"]
    out = []
    for idx, ((label, value, sub, bar_color, fsize), sub_color) in enumerate(zip(cards, sub_colors)):
        x = 48 + idx * 281
        val_y = "59" if fsize == "28" else "58"
        out.append(
            f'  <g transform="translate({x}, 76)">\n'
            f'    <g clip-path="url(#kpiClip)">\n'
            f'      <rect width="261" height="74" fill="#0F172A"/>\n'
            f'      <rect width="261" height="3" fill="{bar_color}" fill-opacity="0.9"/>\n'
            f'    </g>\n'
            f'    <rect width="261" height="74" rx="12" fill="none" stroke="#1E293B" stroke-width="1"/>\n'
            f'    <text x="20" y="30" class="mono" font-size="10.5" font-weight="600" fill="#64748B" letter-spacing="1">{html.escape(label)}</text>\n'
            f'    <text x="20" y="{val_y}" class="sans" font-size="{fsize}" font-weight="700" fill="#F8FAFC">{html.escape(value)}</text>\n'
            f'    <text x="241" y="57" text-anchor="end" class="mono" font-size="10.5" fill="{sub_color}">{html.escape(sub)}</text>\n'
            f'  </g>'
        )
    return "\n\n".join(out)


def render_monthly_card(data: dict) -> str:
    series = data.get("monthly_series") or []
    if not series:
        # Clean fallback snapshot when GraphQL secrets aren't configured
        rows = [
            ("Public Repositories", str(data["public_repos"]), "#38BDF8"),
            ("Original Builds", str(data["original_repos"]), "#34D399"),
            ("Active Since", data["member_since"], "#A5B4FC"),
        ]
        items = []
        for idx, (label, val, color) in enumerate(rows):
            ry = 64 + idx * 36
            items.append(
                f'    <rect x="26" y="{ry - 14}" width="490" height="28" rx="7" fill="#020617" fill-opacity="0.65" stroke="#1E293B" stroke-width="1"/>\n'
                f'    <text x="42" y="{ry + 4}" class="mono" font-size="11.5" fill="#94A3B8">{html.escape(label)}</text>\n'
                f'    <text x="502" y="{ry + 4}" text-anchor="end" class="mono" font-size="12" font-weight="700" fill="{color}">{html.escape(val)}</text>'
            )
        return (
            '    <text x="26" y="30" class="mono" font-size="10.5" font-weight="700" fill="#34D399" letter-spacing="1.2">ACCOUNT SNAPSHOT</text>\n'
            f'    <text x="516" y="30" text-anchor="end" class="mono" font-size="10" fill="#64748B">{data["years_active"]}+ YEARS</text>\n'
            + "\n".join(items)
        )

    total_12m = sum(m["contributions"] for m in series)
    max_val = max((m["contributions"] for m in series), default=1) or 1
    peak_idx = max(range(len(series)), key=lambda i: series[i]["contributions"])
    peak = series[peak_idx]

    baseline_y = 132
    max_bar_h = 62
    col_w = 28
    gap = 13
    start_x = 31  # 31 + 12*28 + 11*13 = 510 -> centered inside 542px card (31px left / 32px right)

    elements = [
        '    <text x="26" y="30" class="mono" font-size="10.5" font-weight="700" fill="#34D399" letter-spacing="1.2">12-MONTH VELOCITY</text>',
        f'    <text x="516" y="30" text-anchor="end" class="mono" font-size="10" fill="#64748B">{format_count(total_12m)} TOTAL · PEAK {peak["label"].upper()} ({format_count(peak["contributions"])})</text>',
        # Subtle stacked bar legend
        '    <circle cx="31" cy="48" r="3" fill="#34D399"/>',
        '    <text x="39" y="51.5" class="mono" font-size="9.5" fill="#94A3B8">Commits</text>',
        '    <circle cx="97" cy="48" r="3" fill="#818CF8"/>',
        '    <text x="105" y="51.5" class="mono" font-size="9.5" fill="#94A3B8">PRs &amp; Reviews</text>',
        f'    <line x1="26" y1="{baseline_y}" x2="516" y2="{baseline_y}" stroke="#1E293B" stroke-width="1"/>',
    ]

    for idx, m in enumerate(series):
        bx = start_x + idx * (col_w + gap)
        total = m["contributions"]
        commits = m["commits"]
        prs = m["prs_and_reviews"]
        is_peak = idx == peak_idx

        if total == 0:
            elements.append(
                f'    <rect x="{bx}" y="{baseline_y - 3}" width="{col_w}" height="3" rx="1.5" fill="#1E293B"/>\n'
                f'    <text x="{bx + col_w / 2:.0f}" y="{baseline_y - 8}" text-anchor="middle" class="mono" font-size="8.5" font-weight="500" fill="#475569">0</text>'
            )
        else:
            total_h = max(6, round((total / max_val) * max_bar_h))
            bar_top = baseline_y - total_h
            denom = max(total, commits + prs, 1)
            pr_h = round((prs / denom) * total_h) if prs > 0 else 0
            commit_h = total_h - pr_h
            clip_id = f"mclip{idx}"
            commit_fill = "#34D399" if is_peak else "#0EA5E9"
            commit_op = "0.95" if is_peak else "0.52"
            pr_fill = "#A78BFA" if is_peak else "#818CF8"
            pr_op = "0.95" if is_peak else "0.62"
            elements.append(
                f'    <clipPath id="{clip_id}"><rect x="{bx}" y="{bar_top}" width="{col_w}" height="{total_h}" rx="5"/></clipPath>\n'
                f'    <g clip-path="url(#{clip_id})">\n'
                f'      <rect x="{bx}" y="{baseline_y - commit_h}" width="{col_w}" height="{commit_h}" fill="{commit_fill}" fill-opacity="{commit_op}"/>\n'
                + (
                    f'      <rect x="{bx}" y="{bar_top}" width="{col_w}" height="{pr_h}" fill="{pr_fill}" fill-opacity="{pr_op}"/>\n'
                    if pr_h > 0
                    else ""
                )
                + f'    </g>'
            )
            if is_peak:
                elements.append(
                    f'    <text x="{bx + col_w / 2:.0f}" y="{bar_top - 6}" text-anchor="middle" class="mono" font-size="9.5" font-weight="700" fill="#6EE7B7">{format_count(total)}</text>'
                )
            else:
                elements.append(
                    f'    <text x="{bx + col_w / 2:.0f}" y="{bar_top - 5}" text-anchor="middle" class="mono" font-size="8.5" font-weight="500" fill="#64748B">{format_count(total)}</text>'
                )

        mo_color = "#F8FAFC" if is_peak else "#64748B"
        elements.append(
            f'    <text x="{bx + col_w / 2:.0f}" y="{baseline_y + 18}" text-anchor="middle" class="mono" font-size="9.5" font-weight="600" fill="{mo_color}">{html.escape(m["label"])}</text>'
        )

    return "\n".join(elements)


def render_svg(data: dict) -> str:
    bar_x, bar_w, bar_h = 26, 490, 12
    widths = compute_bar_widths(data["top_langs"], float(bar_w))
    segments_svg = []
    cum = 0.0
    for idx, ((name, pct, color), w) in enumerate(zip(data["top_langs"], widths)):
        x_start = round(cum, 1)
        cum += w
        x_end = bar_w if idx == len(widths) - 1 else round(cum, 1)
        seg_w = max(1.0, x_end - x_start)
        segments_svg.append(
            f'      <rect x="{x_start:.1f}" y="0" width="{seg_w:.1f}" height="{bar_h}" fill="{color}"/>'
        )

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

    return f"""<svg width="1200" height="368" viewBox="0 0 1200 368" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="GitHub Analytics Snapshot for {html.escape(data['username'])}">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1200" y2="368" gradientUnits="userSpaceOnUse">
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

  <rect x="0.75" y="0.75" width="1198.5" height="366.5" rx="16" fill="url(#bg)" stroke="#1E293B" stroke-width="1.5"/>

  <!-- Section header -->
  <text x="48" y="42" class="mono" font-size="11.5" font-weight="700" fill="#38BDF8" letter-spacing="1.6">GITHUB ANALYTICS</text>
  <text x="1152" y="42" text-anchor="end" class="mono" font-size="11" fill="#64748B">LAST PUSH {html.escape(data['last_push_label'])} · AUTO-SYNCED</text>
  <line x1="48" y1="56" x2="1152" y2="56" stroke="#1E293B" stroke-width="1.2"/>
  <path class="rail-pulse" d="M 48 56 L 1152 56" stroke="#38BDF8" stroke-width="2" stroke-linecap="round" stroke-dasharray="96 1200"/>

  <!-- 4 Symmetric KPI Cards -->
{render_kpi_cards(data)}

  <!-- Bottom Left Card: Language Distribution -->
  <g transform="translate(48, 168)">
    <rect width="542" height="172" rx="12" fill="#0F172A" stroke="#1E293B" stroke-width="1"/>
    <text x="26" y="30" class="mono" font-size="10.5" font-weight="700" fill="#38BDF8" letter-spacing="1.2">TOP LANGUAGES</text>
    <text x="516" y="30" text-anchor="end" class="mono" font-size="10" fill="#64748B">NON-FORK REPOS</text>

    <g transform="translate({bar_x}, 48)" clip-path="url(#barClip)">
      <rect width="{bar_w}" height="{bar_h}" fill="#1E293B"/>
{chr(10).join(segments_svg)}
    </g>

{chr(10).join(legend_svg)}
  </g>

  <!-- Bottom Right Card: 12-Month Velocity (Commits + PRs & Reviews) -->
  <g transform="translate(610, 168)">
    <rect width="542" height="172" rx="12" fill="#0F172A" stroke="#1E293B" stroke-width="1"/>
{render_monthly_card(data)}
  </g>
</svg>
"""


def main() -> int:
    langs_override = None
    merged_override = None
    monthly_override = None
    args = sys.argv[1:]
    i = 0
    while i < len(args):
        if args[i] == "--langs-json" and i + 1 < len(args):
            raw = json.loads(args[i + 1])
            langs_override = [
                (item[0], float(item[1]), LANG_COLORS.get(item[0], DEFAULT_LANG_COLOR))
                for item in raw
            ]
            i += 2
        elif args[i] == "--merged-json" and i + 1 < len(args):
            merged_override = json.loads(args[i + 1])
            i += 2
        elif args[i] == "--monthly-json" and i + 1 < len(args):
            monthly_override = json.loads(args[i + 1])
            i += 2
        else:
            i += 1
    data = fetch_analytics(
        langs_override=langs_override,
        merged_override=merged_override,
        monthly_override=monthly_override,
    )
    svg = render_svg(data)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(svg, encoding="utf-8")
    mode = "unified" if data.get("merged_contribs") else "public-only"
    print(f"Wrote {OUT_PATH} ({len(svg)} bytes, mode={mode})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
