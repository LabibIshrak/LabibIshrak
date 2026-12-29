"""Draw the profile card (stats + languages) as a dark and a light SVG.

Counts your own repositories, plus organisation and shared ones you have commits in.
Private repositories need a personal token (the METRICS_TOKEN secret); without that
secret only public data is counted. This job's logs are public, so never print
repository names here.
Preview locally with saved data: python profile_card.py --data sample.json --out DIR
"""
import argparse
import datetime as dt
import json
import os
import time
import urllib.error
import urllib.request
from html import escape
from pathlib import Path

USER = "LabibIshrak"
# Forks are skipped, except team projects that live here as forks.
TEAM_FORKS = {"Songket", "tewtorify"}
# Copies GitHub does not link as forks: skip the first when the second is counted.
SAME_PROJECT = {"LabibIshrak/lunar-life": "BinaryBandits-Hackathon/lunar-lifeline"}
TOP = 6  # languages shown by name; the rest become "Other"

# Each language keeps its own colour: (dark, light)
COLORS = {
    "Kotlin": ("#338ced", "#257de0"),
    "TypeScript": ("#e76624", "#f47230"),
    "Java": ("#00a888", "#00b894"),
    "Python": ("#d28e05", "#f2a600"),
    "Dart": ("#e24d8b", "#ee7fac"),
    "CSS": ("#0aac23", "#008a17"),
    "C++": ("#9887ef", "#6a4ce2"),
    "JavaScript": ("#eb6263", "#ec4647"),
}
THEMES = {
    "dark": dict(i=0, bg="#0d1117", line="#30363d", ink="#f0f6fc", soft="#9198a1", idle="#262c36", other="#6e7681"),
    "light": dict(i=1, bg="#ffffff", line="#d1d9e0", ink="#1f2328", soft="#59636e", idle="#e6eaef", other="#8c959f"),
}

USER_QUERY = """query($login: String!) { user(login: $login) { id
  contributionsCollection { contributionCalendar { totalContributions
    weeks { contributionDays { date contributionCount } } } } } }"""

REPO_QUERY = """query($login: String!, $id: ID!, $after: String) { user(login: $login) {
  repositories(first: 25, after: $after,
      ownerAffiliations: [OWNER, COLLABORATOR, ORGANIZATION_MEMBER]) {
    pageInfo { hasNextPage endCursor }
    nodes { nameWithOwner name isFork owner { login } parent { nameWithOwner }
      defaultBranchRef { target { ... on Commit { history(author: {id: $id}) { totalCount } } } }
      languages(first: 50, orderBy: {field: SIZE, direction: DESC}) {
        edges { size node { name } } } } } } }"""


def ask(token, query, **variables):
    request = urllib.request.Request(
        "https://api.github.com/graphql",
        json.dumps({"query": query, "variables": {"login": USER, **variables}}).encode(),
        {"Authorization": f"Bearer {token}", "User-Agent": "profile-card"},
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                body = json.load(response)
            break
        except urllib.error.HTTPError as error:
            if error.code == 401:
                raise SystemExit("GitHub rejected the token. Create a new one and update the METRICS_TOKEN secret.")
            if error.code < 500 or attempt == 2:
                raise SystemExit(f"GitHub API returned HTTP {error.code}")
            time.sleep(5)
    errors = body.get("errors") or []
    if errors:  # error text can name private organisations, so log the kinds only
        print("GitHub reported:", ", ".join(sorted({str(e.get("type", "unknown")) for e in errors})))
    user = (body.get("data") or {}).get("user")
    if not user:
        raise SystemExit("GitHub API returned no user data (" + ", ".join(sorted({str(e.get("type", "unknown")) for e in errors})) + ")")
    return user


def commits(repo):
    target = (repo["defaultBranchRef"] or {}).get("target") or {}
    return (target.get("history") or {}).get("totalCount", 0)


def choose(repos):
    """Keep own repositories and shared ones with the user's commits, each project once."""
    kept = {}
    for repo in filter(None, repos):
        mine = repo["owner"]["login"].lower() == USER.lower()
        if mine and repo["isFork"] and repo["name"] not in TEAM_FORKS:
            continue
        if mine or commits(repo):
            kept[repo["nameWithOwner"].lower()] = repo
    same = {copy.lower(): original.lower() for copy, original in SAME_PROJECT.items()}
    return [repo for key, repo in kept.items()
            if ((repo["parent"] or {}).get("nameWithOwner") or "").lower() not in kept
            and same.get(key) not in kept]


def fetch(token):
    user = ask(token, USER_QUERY)
    calendar = user["contributionsCollection"]["contributionCalendar"]
    found, after = [], None
    while True:
        page = ask(token, REPO_QUERY, id=user["id"], after=after)["repositories"]
        found += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    repos = choose(found)
    languages = {}
    for repo in repos:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            languages[name] = languages.get(name, 0) + edge["size"]
    return {
        "total": calendar["totalContributions"],
        "days": [[d["date"], d["contributionCount"]] for w in calendar["weeks"] for d in w["contributionDays"]],
        "repos": len(repos),
        "languages": languages,
    }


def longest_streak(days):
    best = run = 0
    for _, count in days:
        run = run + 1 if count else 0
        best = max(best, run)
    return best


def weekly(days):
    weeks = {}
    for date, count in days:
        day = dt.date.fromisoformat(date)
        start = day - dt.timedelta(days=(day.weekday() + 1) % 7)  # weeks start on Sunday
        weeks[start] = weeks.get(start, 0) + count
    return sorted(weeks.items())


def shares(languages):
    total = sum(languages.values())
    if not total:
        return []
    ranked = sorted(languages.items(), key=lambda item: -item[1])
    named = [item for item in ranked if item[0] in COLORS][:TOP]
    rows = [(name, size / total) for name, size in named]
    rest = 1 - sum(share for _, share in rows)
    return rows + ([("Other", rest)] if rest > 0.0005 else [])


def percent(share):
    return "<1%" if share < 0.01 else f"{share * 100:.0f}%"


def draw(data, theme):
    t = THEMES[theme]
    accent = COLORS["Kotlin"][t["i"]]
    days = data["days"]
    out = []

    def text(x, y, value, size=14, fill=t["soft"], weight=400, anchor="start"):
        out.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" '
                   f'fill="{fill}" text-anchor="{anchor}">{escape(str(value))}</text>')

    # Headline number
    text(40, 96, f'{data["total"]:,}', 60, t["ink"], 700)
    text(40, 124, "contributions in the past year", 15)

    # Supporting stats
    active = sum(1 for _, count in days if count)
    streak = longest_streak(days)
    stats = [(active, "active days"), (f"{streak} day{'s' if streak != 1 else ''}", "longest streak"), (data["repos"], "repositories")]
    for x, (value, label) in zip((40, 138, 262), stats):
        text(x, 178, value, 24, t["ink"], 600)
        text(x, 199, label, 14)

    # Contributions per week
    left, right, base, height = 410, 800, 176, 112
    text(left, 46, "Contributions per week", 14)
    weeks = weekly(days)
    peak = max((count for _, count in weeks), default=0) or 1
    step = (right - left) / len(weeks)
    width = step - 2
    last_label = -100
    for n, (start, count) in enumerate(weeks):
        x = left + n * step
        h = max(4, height * count / peak) if count else 3
        out.append(f'<rect x="{x:.1f}" y="{base - h:.1f}" width="{width:.1f}" height="{h:.1f}" '
                   f'rx="{min(width, h) / 2:.1f}" fill="{accent if count else t["idle"]}"/>')
        new_month = n and start.month != weeks[n - 1][0].month
        if new_month and x - last_label > 58 and x < right - 24:
            text(x, 199, start.strftime("%b"), 14)
            last_label = x

    # Languages
    out.append(f'<line x1="40" x2="800" y1="228" y2="228" stroke="{t["line"]}"/>')
    rows = shares(data["languages"])
    gap, minimum = 3, 6
    room = 760 - gap * max(len(rows) - 1, 0)
    sizes = [max(minimum, share * room) for _, share in rows]
    scale = room / sum(sizes) if sizes else 1
    x = 40
    out.append('<clipPath id="bar"><rect x="40" y="252" width="760" height="14" rx="7"/></clipPath><g clip-path="url(#bar)">')
    for (name, _), size in zip(rows, sizes):
        fill = COLORS[name][t["i"]] if name in COLORS else t["other"]
        out.append(f'<rect x="{x:.1f}" y="252" width="{size * scale:.1f}" height="14" fill="{fill}"/>')
        x += size * scale + gap
    out.append("</g>")
    column = 760 / max(len(rows), 1)
    for n, (name, share) in enumerate(rows):
        x = 40 + n * column
        fill = COLORS[name][t["i"]] if name in COLORS else t["other"]
        out.append(f'<circle cx="{x + 5:.1f}" cy="294" r="5" fill="{fill}"/>')
        text(x + 16, 299, name, 14, t["ink"], 500)
        text(x + 16, 319, percent(share), 14)

    summary = f'{data["total"]} contributions in the past year. Languages: ' + ", ".join(
        f"{name} {percent(share)}" for name, share in rows)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="840" height="344" viewBox="0 0 840 344" role="img" '
            f'aria-label="{escape(summary)}" font-family="-apple-system, BlinkMacSystemFont, \'Segoe UI\', '
            f'\'Noto Sans\', Helvetica, Arial, sans-serif">\n'
            f'<rect x="0.5" y="0.5" width="839" height="343" rx="16" fill="{t["bg"]}" stroke="{t["line"]}"/>\n'
            + "\n".join(out) + "\n</svg>\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", help="saved data to draw instead of calling GitHub")
    parser.add_argument("--out", default=".")
    args = parser.parse_args()
    if args.data:
        data = json.loads(Path(args.data).read_text(encoding="utf-8"))
    else:
        data = fetch(os.environ["CARD_TOKEN"])
    for theme in THEMES:
        path = Path(args.out) / f"profile-card-{theme}.svg"
        path.write_text(draw(data, theme), encoding="utf-8", newline="\n")
        print("wrote", path)


if __name__ == "__main__":
    try:
        main()
    except SystemExit as stop:
        if isinstance(stop.code, str):
            print(f"::error::{stop.code}")  # shown on the run's summary page
            raise SystemExit(1)
        raise
    except Exception as error:  # type and line only: messages could name private repositories
        trace = error.__traceback__
        while trace.tb_next:
            trace = trace.tb_next
        print(f"::error::{type(error).__name__} at line {trace.tb_lineno}")
        raise SystemExit(1)
