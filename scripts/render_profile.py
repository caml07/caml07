#!/usr/bin/env python3
import argparse
import datetime as dt
import json
import math
import pathlib
import re
import subprocess
import urllib.request
from html.parser import HTMLParser

from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
TEMPLATE = ROOT / "README.template.md"
DATA = ROOT / "data" / "profile-data.json"
LOGIN = "caml07"
PROFILE_REPO = f"{LOGIN}/{LOGIN}"


def run_gh(*args):
    proc = subprocess.run(["gh", *args], check=True, capture_output=True, text=True)
    return json.loads(proc.stdout)


def public_search(resource, query, limit=1, sort=None):
    args = ["api", "--method", "GET", f"search/{resource}",
            "-f", f"q={query} is:public -repo:{PROFILE_REPO}",
            "-f", f"per_page={limit}"]
    if sort:
        args += ["-f", f"sort={sort}", "-f", "order=desc"]
    result = run_gh(*args)
    if result.get("incomplete_results"):
        raise RuntimeError(f"GitHub returned incomplete {resource} results")
    return result


class CalendarParser(HTMLParser):
    """Read the same anonymous contribution levels displayed on GitHub."""

    def __init__(self):
        super().__init__()
        self.days = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "td" and "data-date" in attrs and "data-level" in attrs:
            self.days[attrs["data-date"]] = int(attrs["data-level"])


def fetch_calendar():
    url = f"https://github.com/users/{LOGIN}/contributions"
    parser = CalendarParser()
    request = urllib.request.Request(url, headers={"User-Agent": "camfetch-profile/1.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        parser.feed(response.read().decode("utf-8"))
    if len(parser.days) < 300:
        raise ValueError("GitHub contribution calendar is incomplete")
    return parser.days


def fetch_atlas():
    tree = run_gh("api", f"repos/{LOGIN}/OSF-Atlas/git/trees/HEAD?recursive=1")
    if tree.get("truncated"):
        raise RuntimeError("OSF-Atlas tree was truncated")
    paths = [entry["path"] for entry in tree["tree"] if entry["type"] == "blob"]
    episodes = [int(match.group(1)) for path in paths
                if (match := re.fullmatch(r"01 Episodes/OSF (\d+) - .+\.md", path))]
    edges = [list(map(int, match.groups())) for path in paths
             if (match := re.fullmatch(r"\.osf/decisions/(\d+)-to-(\d+)-confirmed\.md", path))]
    valid = set(episodes)
    return {
        "episodes": sorted(episodes),
        "entities": sum(path.startswith("02 Entities/") and path.endswith(".md") for path in paths),
        "connections": sorted(edge for edge in edges if set(edge) <= valid),
    }


def fetch_snapshot(now):
    pages = run_gh("api", "--paginate", "--slurp",
                   f"users/{LOGIN}/repos?per_page=100&type=owner")
    repos = [repo for page in pages for repo in page
             if repo.get("private") is False and repo["full_name"] != PROFILE_REPO]
    commits = public_search("commits", f"author:{LOGIN}", limit=7, sort="committer-date")
    prs = public_search("issues", f"author:{LOGIN} is:pr", limit=4, sort="updated")
    merged = public_search("issues", f"author:{LOGIN} is:pr is:merged")
    recent = []
    for item in commits["items"]:
        repo = item["repository"]
        if repo.get("private") is not False or repo["full_name"] == PROFILE_REPO:
            continue
        recent.append({
            "sha": item["sha"][:7],
            "repo": repo["name"],
            "message": item["commit"]["message"].splitlines()[0],
            "url": item["html_url"],
        })
    recent_prs = [{
        "title": item["title"],
        "repo": item["repository_url"].split("/repos/", 1)[-1],
        "number": item["number"],
        "url": item["html_url"],
        "state": "merged" if item.get("pull_request", {}).get("merged_at") else item["state"],
    } for item in prs["items"]]
    languages = {}
    for repo in repos:
        if repo["fork"]:
            continue
        for name, size in run_gh("api", f"repos/{repo['full_name']}/languages").items():
            languages[name] = languages.get(name, 0) + size
    try:
        calendar = fetch_calendar()
    except (OSError, ValueError) as error:
        print(f"Public calendar unavailable: {error}")
        calendar = {}
    return {
        "login": LOGIN,
        "public_repos": len(repos),
        "forks": sum(bool(repo["fork"]) for repo in repos),
        "stars": sum(repo["stargazers_count"] for repo in repos),
        "public_commits": commits["total_count"],
        "public_prs": prs["total_count"],
        "merged_prs": merged["total_count"],
        "recent_commits": recent,
        "recent_prs": recent_prs,
        "calendar": calendar,
        "languages": languages,
        "atlas": fetch_atlas(),
        "repos": [{"name": repo["name"], "url": repo["html_url"], "fork": repo["fork"],
                   "language": repo["language"]} for repo in repos],
        "generated_at": now.date().isoformat(),
    }


def markdown_text(text):
    return "".join("\\" + c if c in r"\`*_{}[]<>|&" else c for c in str(text))


def render_atlas(atlas, output):
    """An episode timeline. Arcs are confirmed decisions in the public vault."""
    image = Image.new("RGB", (960, 270), "#171b19")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("DejaVuSansMono.ttf", 15)
    small = ImageFont.truetype("DejaVuSansMono.ttf", 12)
    title = ImageFont.truetype("DejaVuSansMono.ttf", 20)
    episodes = atlas["episodes"]
    if not episodes:
        raise ValueError("OSF-Atlas has no episodes")
    lo, hi = min(episodes), max(episodes)
    left, right, baseline = 40, 920, 215

    def xpos(number):
        return left + (number - lo) * (right - left) / max(hi - lo, 1)

    draw.text((40, 20), "OSF / ATLAS", font=title, fill="#c9d3bf")
    draw.text((40, 51), "CONFIRMED EPISODE CONNECTIONS", font=small, fill="#8b9b86")
    for source, target in atlas["connections"]:
        x1, x2 = sorted((xpos(source), xpos(target)))
        height = min(130, 12 + (x2 - x1) * 0.22)
        points = [(x1 + (x2 - x1) * t / 40,
                   baseline - height * math.sin(math.pi * t / 40)) for t in range(41)]
        draw.line(points, fill="#71836b", width=1)
    draw.line((left, baseline, right, baseline), fill="#454f46", width=1)
    linked = {number for edge in atlas["connections"] for number in edge}
    for number in episodes:
        x = xpos(number)
        color = "#c4d2a7" if number in linked else "#58685c"
        draw.line((x, baseline - (5 if number in linked else 2), x, baseline + 4),
                  fill=color, width=2 if number in linked else 1)
    draw.text((left, 234), f"{lo:03d}", font=font, fill="#8b9b86")
    draw.text((right, 234), f"{hi:03d}", anchor="ra", font=font, fill="#8b9b86")
    image.save(output, optimize=True)


def stats_metrics(snapshot):
    return [
        ("public_commits", "Commits"),
        ("public_prs", "Pull requests"),
        ("merged_prs", "Merged PRs"),
        ("public_repos", "Repositories"),
        ("forks", "Owned forks"),
        ("stars", "Stars earned"),
    ]


def render_stats(snapshot, output):
    """Render the public profile metrics and contribution intensity as one PNG."""
    bg, fg, muted = "#171b19", "#d9e1ce", "#93a18d"
    colors = ("#303b34", "#3f5c46", "#597957", "#88a575", "#c1d5a2")
    image = Image.new("RGB", (960, 324), bg)
    draw = ImageDraw.Draw(image)
    title = ImageFont.truetype("DejaVuSansMono.ttf", 21)
    number = ImageFont.truetype("DejaVuSansMono-Bold.ttf", 30)
    label = ImageFont.truetype("DejaVuSansMono.ttf", 14)
    small = ImageFont.truetype("DejaVuSansMono.ttf", 11)
    draw.text((28, 21), "GITHUB STATS", font=title, fill=fg)
    draw.text((932, 28), "caml07 / public", font=label, fill=muted, anchor="ra")

    metrics = stats_metrics(snapshot)
    for i, (key, name) in enumerate(metrics):
        x = 28 + i * 151
        value = snapshot.get(key)
        draw.text((x, 65), f"{value:,}" if value is not None else "—",
                  font=number, fill=fg)
        draw.text((x, 104), name, font=label, fill=muted)
    draw.line((28, 136, 932, 136), fill="#354139")

    draw.text((28, 149), "CONTRIBUTION HISTORY", font=label, fill=fg)
    raw = snapshot.get("calendar", {})
    dates = {dt.date.fromisoformat(day): max(0, min(4, level))
             for day, level in raw.items()}
    if dates:
        end = max(dates)
        start = max(min(dates), end - dt.timedelta(days=370))
        start -= dt.timedelta(days=(start.weekday() + 1) % 7)
        weeks = (end - start).days // 7 + 1
        step = min(16, 846 // max(weeks, 1))
        cell = step - 3
        x0, y0 = 76, 189
        previous_month = None
        for week in range(weeks):
            week_start = start + dt.timedelta(days=week * 7)
            x = x0 + week * step
            if week_start.month != previous_month:
                if week == 0 or week < weeks - 1:
                    draw.text((x, 175), week_start.strftime("%b"), font=small, fill=muted)
                previous_month = week_start.month
            for row in range(7):
                day = week_start + dt.timedelta(days=row)
                if day not in dates:
                    continue
                y = y0 + row * 14
                draw.rounded_rectangle((x, y, x + cell - 1, y + 10),
                                       radius=2, fill=colors[dates[day]])
        for row, day in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
            draw.text((28, y0 + row * 14), day, font=small, fill=muted)
        draw.text((28, 297), f"{min(dates):%b %Y} — {end:%b %Y}", font=small, fill=muted)
        draw.text((754, 297), "Less", font=small, fill=muted)
        for i, color in enumerate(colors):
            x = 793 + i * 16
            draw.rounded_rectangle((x, 297, x + 11, 308), radius=2, fill=color)
        draw.text((932, 297), "More", font=small, fill=muted, anchor="ra")
    else:
        draw.text((28, 196), "Public contribution calendar unavailable.",
                  font=label, fill=muted)
    image.save(output, optimize=True)


def render_calendar(days):
    if not days:
        return "[View contribution history on GitHub](https://github.com/caml07?tab=overview)"
    dates = {dt.date.fromisoformat(day): level for day, level in days.items()}
    start = min(dates) - dt.timedelta(days=(min(dates).weekday() + 1) % 7)
    end = max(dates)
    weeks = (end - start).days // 7 + 1
    symbols = "·░▒▓█"
    labels = ["Sun", "   ", "Tue", "   ", "Thu", "   ", "Sat"]
    rows = []
    for offset in range(7):
        cells = []
        for week in range(weeks):
            day = start + dt.timedelta(days=week * 7 + offset)
            level = dates.get(day)
            cells.append(symbols[max(0, min(4, level))] if level is not None else " ")
        rows.append(labels[offset] + "  " + "".join(cells).rstrip())
    return "#### Contribution history\n\n```text\n" + "\n".join(rows) + "\n```\n<sub>Public profile calendar · low ·░▒▓█ high</sub>"


def render_languages(languages):
    if not languages:
        return ""
    total = sum(languages.values())
    if not total:
        return ""
    rows = []
    for name, size in sorted(languages.items(), key=lambda item: (-item[1], item[0]))[:5]:
        percent = size * 100 / total
        blocks = max(1, round(percent / 5))
        rows.append(f"{name:<14} {'#' * blocks:<20} {percent:5.1f}%")
    return "#### Languages\n\n```text\n" + "\n".join(rows) + "\n```\n<sub>Language bytes in original public repositories; forks excluded.</sub>"


def render_readme(snapshot):
    template = TEMPLATE.read_text(encoding="utf-8")
    atlas = snapshot.get("atlas", {})
    atlas_section = ""
    if atlas:
        atlas_section = (f'`{len(atlas["episodes"])} episodes` · `{atlas["entities"]} entities` · `{len(atlas["connections"])} confirmed connections`\n\n'
                         '<details>\n<summary>Episode connection map</summary>\n\n'
                         '<img src="assets/osf-links.png" width="100%" alt="Confirmed episode connections in OSF-Atlas">\n\n</details>')
    stats = " | ".join(
        f"**{snapshot[key]}** {name.lower()}"
        for key, name in stats_metrics(snapshot)
        if key in snapshot
    )
    stats_alt = ", ".join(
        f"{snapshot[key]} {name.lower()}"
        for key, name in stats_metrics(snapshot)
        if key in snapshot
    )
    stats_image = (
        f'<a href="https://github.com/{LOGIN}?tab=overview">'
        f'<img src="assets/github-stats.png" width="100%" alt="GitHub stats: {stats_alt}. Public contribution history."></a>'
    )
    stats_detail = (
        '<details>\n<summary>Contribution history and counts (text)</summary>\n\n'
        + stats + "\n\n" + render_calendar(snapshot.get("calendar", {}))
        + "\n\n</details>"
    )
    activity = ["#### Recent commits", ""]
    for commit in snapshot.get("recent_commits", [])[:5]:
        activity.append(f"- [`{commit['sha']}`]({commit['url']}) · {markdown_text(commit['repo'])} · {markdown_text(commit['message'])}")
    if len(activity) == 2:
        activity.append("No public commits indexed.")
    if snapshot.get("recent_prs"):
        activity.extend(["", "#### Recent pull requests", ""])
        for pr in snapshot["recent_prs"][:4]:
            activity.append(f"- [#{pr['number']}]({pr['url']}) · {markdown_text(pr['repo'])} · {markdown_text(pr['title'])} · `{pr['state']}`")
    repo_lines = ["<details>", "<summary>All public repositories</summary>", ""]
    for repo in sorted(snapshot.get("repos", []), key=lambda repo: (repo["fork"], repo["name"].lower())):
        kind = "fork" if repo["fork"] else (repo["language"] or "repository")
        repo_lines.append(f"- [{markdown_text(repo['name'])}]({repo['url']}) · `{markdown_text(kind)}`")
    repo_lines.extend(["", "</details>"])
    replacements = {
        "ATLAS": atlas_section,
        "STATS": stats_image,
        "CONTRIBUTIONS": stats_detail,
        "ACTIVITY": "\n".join(activity),
        "LANGUAGES": render_languages(snapshot.get("languages", {})),
        "REPOSITORIES": "\n".join(repo_lines),
        "UPDATED": snapshot["generated_at"],
    }
    for key, value in replacements.items():
        template = template.replace("{{" + key + "}}", value)
    return template.rstrip() + "\n"


def main():
    parser = argparse.ArgumentParser(description="Generate the field-terminal profile.")
    parser.add_argument("--at", help="UTC ISO timestamp (preview/testing only)")
    parser.add_argument("--offline", action="store_true", help="Use saved public metrics")
    args = parser.parse_args()
    now = dt.datetime.fromisoformat(args.at) if args.at else dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        parser.error("--at must include a UTC offset")
    now = now.astimezone(dt.timezone.utc)
    snapshot = json.loads(DATA.read_text()) if args.offline else fetch_snapshot(now)
    snapshot.pop("portrait", None)
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    render_atlas(snapshot["atlas"], assets / "osf-links.png")
    render_stats(snapshot, assets / "github-stats.png")
    README.write_text(render_readme(snapshot), encoding="utf-8")
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("Refreshed GitHub metrics and OSF Atlas in README.md")


if __name__ == "__main__":
    main()
