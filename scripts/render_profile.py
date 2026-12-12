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
PORTRAITS = ROOT / "portraits"
LOGIN = "caml07"
PROFILE_REPO = f"{LOGIN}/{LOGIN}"
WIDTH, HEIGHT = 44, 22
REFRESH_SECONDS = 6 * 60 * 60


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
        "recent_commits": recent,
        "recent_prs": recent_prs,
        "calendar": calendar,
        "languages": languages,
        "atlas": fetch_atlas(),
        "repos": [{"name": repo["name"], "url": repo["html_url"], "fork": repo["fork"],
                   "language": repo["language"]} for repo in repos],
        "generated_at": now.date().isoformat(),
    }


def select_portrait(now, paths=None):
    paths = list(PORTRAITS.glob("*.txt")) if paths is None else list(paths)
    if not paths:
        raise ValueError("No ASCII portraits found")
    paths.sort(key=lambda path: (path.stem.split("-")[1], path.name))
    index = int(now.timestamp()) // REFRESH_SECONDS % len(paths)
    return paths[index]


def markdown_text(text):
    return "".join("\\" + c if c in r"\`*_{}[]<>|&" else c for c in str(text))


def portrait_rows(portrait):
    rows = portrait.read_text(encoding="ascii").splitlines()
    if len(rows) != HEIGHT or any(len(line) > WIDTH for line in rows):
        raise ValueError(f"Invalid portrait size: {portrait.name}")
    return [row.ljust(WIDTH) for row in rows]


def render_color(snapshot, portrait, output):
    rows = portrait_rows(portrait)
    rgb_rows = portrait.with_suffix(".rgb").read_text(encoding="ascii").splitlines()
    if len(rgb_rows) != HEIGHT or any(len(row) != WIDTH * 6 for row in rgb_rows):
        raise ValueError(f"Invalid portrait colors: {portrait.name}")
    font = ImageFont.truetype("DejaVuSansMono.ttf", 16)
    cell, line_height, padding = 10, 19, 18
    image = Image.new("RGB", (padding * 2 + cell * WIDTH, padding * 2 + line_height * HEIGHT), "#171b19")
    draw = ImageDraw.Draw(image)
    for y, row in enumerate(rows):
        for x, glyph in enumerate(row):
            if glyph == " ":
                continue
            raw = rgb_rows[y][x * 6:x * 6 + 6]
            rgb = tuple(round(int(raw[i:i + 2], 16) * 0.79 + 48) for i in (0, 2, 4))
            draw.text((padding + x * cell, padding + y * line_height), glyph, font=font, fill=rgb)
    image.save(output, optimize=True)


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


def render_readme(snapshot, portrait):
    template = TEMPLATE.read_text(encoding="utf-8")
    whoami = """<table>
<tr>
<td width="36%" align="center"><img src="camfetch.png" width="260" alt="Rotating colored ASCII portrait"></td>
<td><pre>caml07@github

role    : little engineer
system  : Linux / Niri
shell   : fish
notes   : Obsidian
study   : computer science</pre></td>
</tr>
</table>"""
    atlas = snapshot.get("atlas", {})
    atlas_section = ""
    if atlas:
        atlas_section = (f'<a href="https://github.com/caml07/OSF-Atlas"><img src="assets/osf-links.png" width="100%" alt="Timeline of confirmed connections between OSF episodes"></a>\n\n'
                         f'`{len(atlas["episodes"])} episodes` · `{atlas["entities"]} entities` · `{len(atlas["connections"])} confirmed connections`')
    stats = " | ".join([
        f"**{snapshot['public_commits']}** commits",
        f"**{snapshot['public_prs']}** pull requests",
        f"**{snapshot['public_repos']}** repositories",
        f"**{snapshot['forks']}** forks",
        f"**{snapshot['stars']}** stars",
    ])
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
        "WHOAMI": whoami,
        "ATLAS": atlas_section,
        "STATS": stats,
        "CONTRIBUTIONS": render_calendar(snapshot.get("calendar", {})),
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
    portrait = select_portrait(now)
    snapshot["portrait"] = portrait.name
    render_color(snapshot, portrait, ROOT / "camfetch.png")
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    render_atlas(snapshot["atlas"], assets / "osf-links.png")
    README.write_text(render_readme(snapshot, portrait), encoding="utf-8")
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Rendered {portrait.name} and OSF atlas into README.md")


if __name__ == "__main__":
    main()
