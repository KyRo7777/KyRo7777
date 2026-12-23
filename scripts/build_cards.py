"""Build the profile's SVG stat cards from the GitHub GraphQL API.

Needs GITHUB_TOKEN and GITHUB_REPOSITORY_OWNER, both supplied by GitHub Actions.
Standard library only.
"""
import csv
import datetime as dt
import json
import os
import urllib.error
import urllib.request
from collections import Counter
from html import escape
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets"
FONT = "-apple-system,'Segoe UI',Helvetica,Arial,sans-serif"
THEMES = {
    "light": dict(bg="#ffffff", line="#d0d7de", text="#1f2328", dim="#59636e", accent="#1a7f37", title="#0969da"),
    "dark": dict(bg="#282c34", line="#3e4451", text="#e6edf3", dim="#e58a90", accent="#8eb573", title="#e4bf7a"),
}
PAINT = "https://raw.githubusercontent.com/{}/contribution-art/main/paint.csv"
SHADES = {"FIRST_QUARTILE": .3, "SECOND_QUARTILE": .5, "THIRD_QUARTILE": .75, "FOURTH_QUARTILE": 1}
QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    followers { totalCount }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount contributionLevel } }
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
            user["paint"] = fetch_paint(login)
            return user
        cursor = page["pageInfo"]["endCursor"]


def fetch_paint(login):
    """Return {date: commits} that only draw on the graph, or nothing once that repository is gone."""
    try:
        with urllib.request.urlopen(PAINT.format(login), timeout=30) as response:
            return {row["date"]: int(row["dots"]) for row in csv.DictReader(response.read().decode().splitlines())}
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return {}
        raise


def text(x, y, value, fill, size=13, weight=400, anchor="start"):
    return (f'<text x="{x}" y="{y}" fill="{fill}" font-size="{size}" '
            f'font-weight="{weight}" text-anchor="{anchor}">{escape(str(value))}</text>')


def card(width, height, title, body, t):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
            f'width="{width}" height="{height}" role="img" aria-label="{escape(title)}" '
            f'font-family="{FONT}">'
            f'<rect x=".5" y=".5" width="{width - 1}" height="{height - 1}" rx="8" '
            f'fill="{t["bg"]}" stroke="{t["line"]}"/>'
            + text(20, 32, title, t["title"], 15, 600) + "".join(body) + "</svg>\n")


def overview(user, t):
    repos = user["repositories"]
    stats = [
        ("Contributions, last 12 months" + (", without the drawing" if user["paint"] else ""), sum(work(user))),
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


def calendar_days(user):
    weeks = user["contributionsCollection"]["contributionCalendar"]["weeks"]
    return [(i, dt.date.fromisoformat(d["date"]), d["contributionCount"], d["contributionLevel"])
            for i, week in enumerate(weeks) for d in week["contributionDays"]]


def work(user):
    """Contributions per day, leaving out the commits that only draw on the graph."""
    return [max(0, n - user["paint"].get(date.isoformat(), 0)) for _, date, n, _ in calendar_days(user)]


def streaks(counts):
    """Return (current, longest). A zero today does not end the current streak yet."""
    run = longest = 0
    for n in counts:
        run = run + 1 if n else 0
        longest = max(longest, run)
    current = 0
    for n in reversed(counts[:-1] if counts and not counts[-1] else counts):
        if not n:
            break
        current += 1
    return current, longest


def streak(user, t):
    counts = work(user)
    current, longest = streaks(counts)
    body = [text(840, 32, "The drawing on my graph is not counted", t["dim"], 12, 400, "end")] if user["paint"] else []
    for x, value, label in ((150, sum(counts), "Total contributions"),
                            (430, current, "Current streak (days)"),
                            (710, longest, "Longest streak (days)")):
        body += [text(x, 88, f"{value:,}", t["accent"], 32, 700, "middle"),
                 text(x, 116, label, t["dim"], 13, 400, "middle")]
    return card(860, 140, "Contribution streaks, last 12 months", body, t)


def snake(user, t):
    """A snake crosses the contribution grid column by column and eats each square."""
    days = calendar_days(user)
    pitch, seconds = 15, 45
    columns = days[-1][0] + 1
    left = (860 - columns * pitch) / 2
    path = [(c, r) for c in range(columns) for r in (range(7) if c % 2 == 0 else range(6, -1, -1))]
    order = {cell: i for i, cell in enumerate(path)}
    body = []
    for week, date, _, level in days:
        row = (date.weekday() + 1) % 7  # GitHub weeks start on Sunday
        x, y = left + week * pitch, 52 + row * pitch
        square = f'<rect x="{x:.1f}" y="{y}" width="12" height="12" rx="2" '
        body.append(square + f'fill="{t["line"]}" opacity=".6"/>')
        if level in SHADES:
            eaten = (order[week, row] + 1) / (len(path) + 1)
            body.append(square + f'fill="{t["accent"]}" opacity="{SHADES[level]}">'
                        f'<animate attributeName="visibility" calcMode="discrete" values="visible;hidden" '
                        f'keyTimes="0;{eaten:.4f}" dur="{seconds}s" repeatCount="indefinite"/></rect>')
    route = "M0 0" + "".join(f"L{c * pitch} {r * pitch}" for c, r in path[1:])
    for k in range(5, -1, -1):  # tail first, so the head is drawn on top
        size = 13 - k
        offset = (12 - size) / 2
        body.append(f'<rect x="{left + offset:.1f}" y="{52 + offset}" width="{size}" height="{size}" rx="4" '
                    f'fill="{t["title"]}"><animateMotion path="{route}" dur="{seconds}s" '
                    f'begin="{k * seconds / len(path):.3f}s" repeatCount="indefinite"/></rect>')
    return card(860, 175, "Snake eating my contributions", body, t)


def build(user, out=ASSETS):
    out.mkdir(parents=True, exist_ok=True)
    for theme, colors in THEMES.items():
        for draw in (overview, languages, streak, snake):
            (out / f"{draw.__name__}-{theme}.svg").write_text(draw(user, colors), encoding="utf-8")


if __name__ == "__main__":
    build(fetch(os.environ["GITHUB_REPOSITORY_OWNER"], os.environ["GITHUB_TOKEN"]))
