"""Generate a dark-themed Languages & Activity SVG card from GitHub API data."""

from __future__ import annotations

import datetime as dt
import html
import json
import math
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

USERNAME = os.getenv("GITHUB_USERNAME", "ferreiratheone")
TOKEN = os.getenv("GITHUB_TOKEN", "")
OUTPUT_PATH = Path(os.getenv("STATS_OUTPUT", "assets/languages-activity.svg"))
EXCLUDE_LANGS = {
    lang.strip() for lang in os.getenv("EXCLUDE_LANGS", "").split(",") if lang.strip()
}

LANG_COLORS = {
    "TypeScript": "#3178C6",
    "JavaScript": "#F1E05A",
    "Python": "#3572A5",
    "HTML": "#E34C26",
    "CSS": "#A855F7",
    "PLpgSQL": "#336791",
    "SQL": "#336791",
    "C++": "#F34B7D",
    "C#": "#178600",
    "C": "#64748B",
    "Java": "#B07219",
    "Shell": "#89E051",
    "Dockerfile": "#384D54",
    "Go": "#00ADD8",
    "Rust": "#DEA584",
}
FALLBACK_COLORS = ["#00F5A0", "#38BDF8", "#A855F7", "#F59E0B", "#EC4899"]


def http_get_json(url: str, headers: dict[str, str] | None = None) -> dict | list:
    req_headers = {"User-Agent": f"{USERNAME}-profile-stats"}
    if headers:
        req_headers.update(headers)
    if TOKEN:
        req_headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_get_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": f"{USERNAME}-profile-stats"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def fetch_graphql_stats() -> dict | None:
    if not TOKEN:
        return None
    query = """
    query($login: String!) {
      user(login: $login) {
        repositories(ownerAffiliations: OWNER, isFork: false, first: 100) {
          totalCount
          nodes {
            stargazerCount
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node {
                  name
                  color
                }
              }
            }
          }
        }
        pullRequests {
          totalCount
        }
        contributionsCollection {
          totalCommitContributions
          restrictedContributionsCount
          contributionCalendar {
            totalContributions
          }
        }
      }
    }
    """
    payload = json.dumps({"query": query, "variables": {"login": USERNAME}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": f"{USERNAME}-profile-stats",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        user = result.get("data", {}).get("user")
        if not user:
            return None
        repos_data = user["repositories"]
        lang_bytes: dict[str, int] = {}
        lang_colors: dict[str, str] = {}
        stars = 0
        for repo in repos_data["nodes"]:
            stars += repo["stargazerCount"]
            for edge in repo["languages"]["edges"]:
                name = edge["node"]["name"]
                if name in EXCLUDE_LANGS:
                    continue
                lang_bytes[name] = lang_bytes.get(name, 0) + edge["size"]
                if edge["node"].get("color"):
                    lang_colors[name] = edge["node"]["color"]

        contrib = user["contributionsCollection"]
        commits_last_year = (
            contrib["totalCommitContributions"] + contrib["restrictedContributionsCount"]
        )
        if commits_last_year == 0:
            commits_last_year = contrib["contributionCalendar"]["totalContributions"]

        return {
            "repos": repos_data["totalCount"],
            "commits": commits_last_year,
            "prs": user["pullRequests"]["totalCount"],
            "stars": stars,
            "lang_bytes": lang_bytes,
            "lang_colors": lang_colors,
        }
    except Exception:
        return None


def fetch_rest_stats() -> dict:
    user = http_get_json(f"https://api.github.com/users/{USERNAME}")
    repos = []
    page = 1
    while True:
        chunk = http_get_json(
            f"https://api.github.com/users/{USERNAME}/repos?per_page=100&page={page}"
        )
        if not chunk:
            break
        repos.extend(chunk)
        page += 1

    own_repos = [r for r in repos if not r.get("fork")]
    stars = sum(r.get("stargazers_count", 0) for r in own_repos)
    lang_bytes: dict[str, int] = {}

    for r in own_repos:
        try:
            langs = http_get_json(r["languages_url"])
            for k, v in langs.items():
                if k in EXCLUDE_LANGS:
                    continue
                lang_bytes[k] = lang_bytes.get(k, 0) + v
        except Exception:
            pass

    prs = 0
    try:
        pr_res = http_get_json(
            f"https://api.github.com/search/issues?q=author:{USERNAME}+type:pr"
        )
        prs = pr_res.get("total_count", 0)
    except Exception:
        pass

    commits = 0
    try:
        contrib_html = http_get_text(f"https://github.com/users/{USERNAME}/contributions")
        m = re.search(r"([\d,]+)\s+contributions?\s+in\s+the\s+last\s+year", contrib_html)
        if m:
            commits = int(m.group(1).replace(",", ""))
    except Exception:
        pass

    return {
        "repos": user.get("public_repos", len(own_repos)),
        "commits": commits,
        "prs": prs,
        "stars": stars,
        "lang_bytes": lang_bytes,
        "lang_colors": {},
    }


def format_pct(pct: float) -> str:
    if pct >= 10:
        return f"{round(pct)}%"
    return f"{pct:.1f}%"


def pentagon_point(cx: float, cy: float, radius: float, index: int) -> tuple[float, float]:
    angle = math.radians(-90 + index * 72)
    return cx + radius * math.cos(angle), cy + radius * math.sin(angle)


def build_svg(stats: dict) -> str:
    lang_bytes: dict[str, int] = stats["lang_bytes"]
    lang_colors: dict[str, str] = stats.get("lang_colors", {})
    sorted_langs = sorted(lang_bytes.items(), key=lambda x: x[1], reverse=True)[:5]

    if not sorted_langs:
        sorted_langs = [("TypeScript", 100)]

    total_top = sum(v for _, v in sorted_langs) or 1
    max_val = sorted_langs[0][1] or 1

    # Ensure 5 axes on radar chart even if user has fewer than 5 languages
    radar_items = list(sorted_langs)
    while len(radar_items) < 5:
        radar_items.append(("—", 0))

    # Build radar grid & polygon
    cx, cy = 229.0, 186.0
    max_r = 90.0
    grid_levels = [0.25, 0.50, 0.75, 1.0]

    grid_polygons = []
    for lvl in grid_levels:
        pts = " ".join(
            f"{pentagon_point(cx, cy, max_r * lvl, i)[0]:.1f},{pentagon_point(cx, cy, max_r * lvl, i)[1]:.1f}"
            for i in range(5)
        )
        grid_polygons.append(
            f'<polygon points="{pts}" fill="none" stroke="#2D3748" stroke-width="1" />'
        )

    axis_lines = []
    vertex_labels = []
    for i, (name, _) in enumerate(radar_items):
        vx, vy = pentagon_point(cx, cy, max_r, i)
        axis_lines.append(
            f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{vx:.1f}" y2="{vy:.1f}" stroke="#2D3748" stroke-width="1" />'
        )
        lx, ly = pentagon_point(cx, cy, max_r + 18, i)
        if i == 0:
            anchor, dy = "middle", -2
        elif i in (1, 2):
            anchor, dy = "start", 4
        else:
            anchor, dy = "end", 4
        vertex_labels.append(
            f'<text x="{lx:.1f}" y="{ly + dy:.1f}" text-anchor="{anchor}" fill="#F3F4F6" font-size="13" font-weight="500" class="sans">{html.escape(name)}</text>'
        )

    data_pts_coords = []
    for i, (_, val) in enumerate(radar_items):
        ratio = math.sqrt(val) / math.sqrt(max_val) if val > 0 else 0.08
        ratio = max(0.14, min(1.0, ratio))
        px, py = pentagon_point(cx, cy, max_r * ratio, i)
        data_pts_coords.append((px, py))

    data_poly_str = " ".join(f"{x:.1f},{y:.1f}" for x, y in data_pts_coords)
    data_dots = [
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.2" fill="#00F5A0" stroke="#041510" stroke-width="1" />'
        for x, y in data_pts_coords
    ]

    # Build stacked bar & individual progress bars
    bar_x = 478.0
    bar_w = 386.0
    stacked_rects = []
    curr_x = bar_x
    for idx, (name, val) in enumerate(sorted_langs):
        color = LANG_COLORS.get(name) or lang_colors.get(name) or FALLBACK_COLORS[idx % len(FALLBACK_COLORS)]
        seg_w = (val / total_top) * bar_w
        if idx == len(sorted_langs) - 1:
            seg_w = max(0.0, (bar_x + bar_w) - curr_x)
        stacked_rects.append(
            f'<rect x="{curr_x:.2f}" y="68" width="{seg_w:.2f}" height="8" fill="{color}" />'
        )
        curr_x += seg_w

    lang_rows = []
    start_y = 104
    row_step = 44
    for idx, (name, val) in enumerate(sorted_langs):
        y = start_y + idx * row_step
        pct = (val / total_top) * 100.0
        color = LANG_COLORS.get(name) or lang_colors.get(name) or FALLBACK_COLORS[idx % len(FALLBACK_COLORS)]
        fill_w = max(4.0, (pct / 100.0) * bar_w)
        lang_rows.append(
            f"""
    <circle cx="484" cy="{y - 4}" r="5" fill="{color}" />
    <text x="498" y="{y}" fill="#F9FAFB" font-size="14" font-weight="500" class="sans">{html.escape(name)}</text>
    <text x="864" y="{y}" text-anchor="end" fill="#00F5A0" font-size="13.5" font-weight="600" class="mono">{format_pct(pct)}</text>
    <rect x="478" y="{y + 10}" width="{bar_w}" height="6" rx="3" fill="#1F2937" />
    <rect x="478" y="{y + 10}" width="{fill_w:.2f}" height="6" rx="3" fill="{color}" />"""
        )

    today_str = dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).strftime("%Y-%m-%d")

    return f"""<svg viewBox="0 0 900 470" width="100%" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <clipPath id="stackedBarClip">
      <rect x="478" y="68" width="386" height="8" rx="4" />
    </clipPath>
  </defs>

  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }}
    .mono {{ font-family: "JetBrains Mono", "Fira Code", Consolas, Monaco, monospace; }}
  </style>

  <!-- Outer Card -->
  <rect x="1.5" y="1.5" width="897" height="467" rx="12" fill="#020406" stroke="#D1D5DB" stroke-opacity="0.85" stroke-width="1.5" />

  <!-- Top Left Panel: Radar de linguagens -->
  <rect x="16" y="16" width="426" height="332" rx="10" fill="#05080B" stroke="#9CA3AF" stroke-opacity="0.65" stroke-width="1.1" />
  <text x="36" y="46" fill="#00F5A0" font-size="17" font-weight="700" class="sans">Radar de linguagens</text>

  {"".join(grid_polygons)}
  {"".join(axis_lines)}
  <polygon points="{data_poly_str}" fill="#00F5A0" fill-opacity="0.22" stroke="#00F5A0" stroke-width="2.2" stroke-linejoin="round" />
  {"".join(data_dots)}
  {"".join(vertex_labels)}

  <text x="36" y="330" fill="#D1D5DB" font-size="11.5" class="sans">Proporção de código por linguagem, escala raiz quadrada</text>

  <!-- Top Right Panel: Principais linguagens -->
  <rect x="458" y="16" width="426" height="332" rx="10" fill="#05080B" stroke="#9CA3AF" stroke-opacity="0.65" stroke-width="1.1" />
  <text x="478" y="46" fill="#00F5A0" font-size="17" font-weight="700" class="sans">Principais linguagens</text>

  <g clip-path="url(#stackedBarClip)">
    {"".join(stacked_rects)}
  </g>
  {"".join(lang_rows)}

  <text x="478" y="330" fill="#9CA3AF" font-size="11.5" class="sans">atualizado em {today_str}</text>

  <!-- Bottom Summary Bar -->
  <rect x="16" y="364" width="868" height="90" rx="10" fill="#05080B" stroke="#9CA3AF" stroke-opacity="0.65" stroke-width="1.1" />

  <line x1="233" y1="382" x2="233" y2="436" stroke="#374151" stroke-width="1" />
  <line x1="450" y1="382" x2="450" y2="436" stroke="#374151" stroke-width="1" />
  <line x1="667" y1="382" x2="667" y2="436" stroke="#374151" stroke-width="1" />

  <text x="40" y="394" fill="#E5E7EB" font-size="12.5" class="sans">Repositórios</text>
  <text x="40" y="430" fill="#00F5A0" font-size="25" font-weight="700" class="sans">{stats["repos"]}</text>

  <text x="257" y="394" fill="#E5E7EB" font-size="12.5" class="sans">Commits no último ano</text>
  <text x="257" y="430" fill="#00F5A0" font-size="25" font-weight="700" class="sans">{stats["commits"]}</text>

  <text x="474" y="394" fill="#E5E7EB" font-size="12.5" class="sans">Pull requests</text>
  <text x="474" y="430" fill="#00F5A0" font-size="25" font-weight="700" class="sans">{stats["prs"]}</text>

  <text x="691" y="394" fill="#E5E7EB" font-size="12.5" class="sans">Estrelas recebidas</text>
  <text x="691" y="430" fill="#00F5A0" font-size="25" font-weight="700" class="sans">{stats["stars"]}</text>
</svg>
"""


def main() -> None:
    stats = fetch_graphql_stats()
    if stats is None:
        stats = fetch_rest_stats()

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    svg = build_svg(stats)
    OUTPUT_PATH.write_text(svg, encoding="utf-8")
    print(f"Generated {OUTPUT_PATH} for @{USERNAME}: repos={stats['repos']}, commits={stats['commits']}, prs={stats['prs']}, stars={stats['stars']}")


if __name__ == "__main__":
    main()
