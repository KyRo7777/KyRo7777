"""Build the profile's SVG stat cards from the GitHub GraphQL API.

Needs GITHUB_TOKEN and GITHUB_REPOSITORY_OWNER, both supplied by GitHub Actions.
Standard library only.
"""
import json
import os
import urllib.request
from collections import Counter
from html import escape
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets"
FONT = "-apple-system,'Segoe UI',Helvetica,Arial,sans-serif"
THEMES = {
    "light": dict(bg="#ffffff", line="#d0d7de", text="#1f2328", dim="#59636e", accent="#0969da"),
    "dark": dict(bg="#0d1117", line="#30363d", text="#e6edf3", dim="#9198a1", accent="#4493f8"),
}
QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    followers { totalCount }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
    repositories(first: 100, after: $cursor, ownerAffiliations: OWNER, privacy: PUBLIC, isFork: false) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes { stargazerCount primaryLanguage { name color } }
    }
  }
}
"""


def fetch(login, token):
    """Return the user object with every page of repositories merged in."""
    user, repos, cursor = None, [], None
    while True:
        body = json.dumps({"query": QUERY, "variables": {"login": login, "cursor": cursor}})
        request = urllib.request.Request(
            "https://api.github.com/graphql",
            data=body.encode(),
            headers={"Authorization": f"Bearer {token}", "User-Agent": "profile-cards"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.load(response)
        if result.get("errors"):
            raise SystemExit(f"GitHub API error: {result['errors']}")
        user = user or result["data"]["user"]
        page = result["data"]["user"]["repositories"]
        repos += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            user["repositories"]["nodes"] = repos
            return user
        cursor = page["pageInfo"]["endCursor"]


def text(x, y, value, fill, size=13, weight=400, anchor="start"):
    return (f'<text x="{x}" y="{y}" fill="{fill}" font-size="{size}" '
            f'font-weight="{weight}" text-anchor="{anchor}">{escape(str(value))}</text>')


def card(width, height, title, body, t):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
            f'width="{width}" height="{height}" role="img" aria-label="{escape(title)}" '
            f'font-family="{FONT}">'
            f'<rect x=".5" y=".5" width="{width - 1}" height="{height - 1}" rx="8" '
            f'fill="{t["bg"]}" stroke="{t["line"]}"/>'
            + text(20, 32, title, t["text"], 15, 600) + "".join(body) + "</svg>\n")


def overview(user, t):
    repos = user["repositories"]
    calendar = user["contributionsCollection"]["contributionCalendar"]
    stats = [
        ("Contributions, last 12 months", calendar["totalContributions"]),
        ("Public repositories", repos["totalCount"]),
        ("Stars earned", sum(r["stargazerCount"] for r in repos["nodes"])),
        ("Followers", user["followers"]["totalCount"]),
    ]
    body = []
    for i, (label, value) in enumerate(stats):
        y = 66 + i * 30
        body += [text(20, y, label, t["dim"]), text(400, y, f"{value:,}", t["text"], 15, 600, "end")]
    return card(420, 180, "GitHub at a glance", body, t)


def languages(user, t):
    langs = [r["primaryLanguage"] for r in user["repositories"]["nodes"] if r["primaryLanguage"]]
    colors = {lang["name"]: lang["color"] or "#8b949e" for lang in langs}
    counts = Counter(lang["name"] for lang in langs)
    if not counts:
        return card(420, 180, "Languages by repository",
                    [text(20, 66, "No public repositories with code yet", t["dim"])], t)
    total, body, x = sum(counts.values()), [], 20.0
    top = counts.most_common(6)
    if len(counts) > 6:
        top = top[:5] + [("Other", total - sum(n for _, n in top[:5]))]
        colors["Other"] = "#8b949e"
    for i, (name, n) in enumerate(top):
        width = 380 * n / total
        body.append(f'<rect x="{x:.1f}" y="50" width="{width:.1f}" height="10" fill="{colors[name]}"/>')
        x += width
        cx, cy = 20 + (i % 2) * 195, 90 + (i // 2) * 28
        body += [f'<circle cx="{cx + 5}" cy="{cy - 4}" r="5" fill="{colors[name]}"/>',
                 text(cx + 18, cy, f"{name}  {100 * n / total:.0f}%", t["text"])]
    return card(420, 180, "Languages by repository", body, t)


def activity(user, t):
    weeks = user["contributionsCollection"]["contributionCalendar"]["weeks"]
    totals = [sum(d["contributionCount"] for d in w["contributionDays"]) for w in weeks]
    peak, step, body = max(totals + [1]), 820 / len(weeks), []
    month = None
    for i, (week, n) in enumerate(zip(weeks, totals)):
        x, start = 20 + i * step, week["contributionDays"][0]["date"]
        height = max(2, 110 * n / peak)
        body.append(f'<rect x="{x:.1f}" y="{165 - height:.1f}" width="{step - 3:.1f}" height="{height:.1f}" '
                    f'rx="2" fill="{t["accent"] if n else t["line"]}"><title>Week of {start}: {n}</title></rect>')
        if start[5:7] != month and i < len(weeks) - 2:
            if month is not None:
                name = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[int(start[5:7]) - 1]
                body.append(text(f"{x:.1f}", 186, name, t["dim"], 11))
            month = start[5:7]
    body.append(text(840, 32, f"Best week: {max(totals)}", t["dim"], 12, 400, "end"))
    return card(860, 200, "Contributions per week, last 12 months", body, t)


def build(user, out=ASSETS):
    out.mkdir(parents=True, exist_ok=True)
    for theme, colors in THEMES.items():
        for draw in (overview, languages, activity):
            (out / f"{draw.__name__}-{theme}.svg").write_text(draw(user, colors), encoding="utf-8")


if __name__ == "__main__":
    build(fetch(os.environ["GITHUB_REPOSITORY_OWNER"], os.environ["GITHUB_TOKEN"]))
