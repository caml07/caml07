#!/usr/bin/env python3
import argparse
import datetime as dt
import json
import pathlib
import subprocess

from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
TEMPLATE = ROOT / "README.template.md"
DATA = ROOT / "data" / "profile-data.json"
PORTRAITS = ROOT / "portraits"
LOGIN = "caml07"
PROFILE_REPO = f"{LOGIN}/{LOGIN}"
BANNER = r"""   ___                  __ _____
  / __\__ _ _ __ ___   / // _  / ___ _ __
 / /  / _` | '_ ` _ \ / / \// / / _ \ '_ \
/ /__| (_| | | | | | / /___/ //\  __/ | | |
\____/\__,_|_| |_| |_\____/____/\___|_| |_|"""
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


def fetch_snapshot(now):
    pages = run_gh("api", "--paginate", "--slurp",
                   f"users/{LOGIN}/repos?per_page=100&type=owner")
    repos = [repo for page in pages for repo in page
             if repo.get("private") is False and repo["full_name"] != PROFILE_REPO]
    commits = public_search("commits", f"author:{LOGIN}", limit=5, sort="committer-date")
    prs = public_search("issues", f"author:{LOGIN} is:pr", limit=2, sort="updated")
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
    return {
        "login": LOGIN,
        "public_repos": len(repos),
        "forks": sum(bool(repo["fork"]) for repo in repos),
        "stars": sum(repo["stargazers_count"] for repo in repos),
        "public_commits": commits["total_count"],
        "public_prs": prs["total_count"],
        "recent_commits": recent,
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
    return "".join("\\" + c if c in "\\`*_{}[]<>|&" else c for c in str(text))


def render_fetch(snapshot, portrait):
    art = portrait.read_text(encoding="ascii").splitlines()
    if len(art) != HEIGHT or any(len(line) > WIDTH for line in art):
        raise ValueError(f"Invalid portrait size: {portrait.name}")
    art = [line.ljust(WIDTH) for line in art]
    fields = [
        ("role", "little engineer"),
        ("os", "CachyOS / niri"),
        ("shell", "fish"),
        ("notes", "Obsidian"),
        ("", ""),
        ("commits", str(snapshot["public_commits"])),
        ("pull reqs", str(snapshot["public_prs"])),
        ("repos", str(snapshot["public_repos"])),
        ("forks", str(snapshot["forks"])),
        ("stars", str(snapshot["stars"])),
        ("", ""),
        ("fieldwork", "OSF-Atlas"),
    ]
    box_width = 31
    lines = [f"{LOGIN}@github", "+" + "-" * box_width + "+"]
    for key, value in fields:
        content = f" {key:<10} : {value}" if key else ""
        lines.append("|" + content.ljust(box_width) + "|")
    lines.append("+" + "-" * box_width + "+")
    lines.append("  [ public / open source ]")
    rows = [f"{left}  {right}".rstrip()
            for left, right in zip(art, lines + [""] * (len(art) - len(lines)))]
    return "```text\n" + BANNER + "\n\n" + "\n".join(rows) + "\n```"


def render_color(snapshot, portrait, output):
    rows = render_fetch(snapshot, portrait).splitlines()[1:-1]
    rgb_rows = portrait.with_suffix(".rgb").read_text(encoding="ascii").splitlines()
    if len(rgb_rows) != HEIGHT or any(len(row) != WIDTH * 6 for row in rgb_rows):
        raise ValueError(f"Invalid portrait colors: {portrait.name}")
    font = ImageFont.truetype("DejaVuSansMono.ttf", 18)
    cell = 11
    line_height = 21
    padding = 24
    image = Image.new("RGB", (padding * 2 + cell * max(map(len, rows)),
                              padding * 2 + line_height * len(rows)), "#14171c")
    draw = ImageDraw.Draw(image)
    art_start = len(BANNER.splitlines()) + 1
    for y, row in enumerate(rows):
        ypos = padding + y * line_height
        if y < art_start:
            draw.text((padding, ypos), row, font=font, fill="#b9c7ef")
            continue
        colors = rgb_rows[y - art_start]
        for x, glyph in enumerate(row[:WIDTH]):
            if glyph == " ":
                continue
            raw = colors[x * 6:x * 6 + 6]
            # Lift dark source colors enough to remain visible on the terminal background.
            color = tuple(round(int(raw[i:i + 2], 16) * 0.76 + 54) for i in (0, 2, 4))
            draw.text((padding + x * cell, ypos), glyph, font=font, fill=color)
        info = row[WIDTH + 2:]
        xpos = padding + (WIDTH + 2) * cell
        if ":" in info and info.startswith("|"):
            label, value = info.split(":", 1)
            draw.text((xpos, ypos), label + ":", font=font, fill="#9db8e8")
            draw.text((xpos + (len(label) + 1) * cell, ypos), value, font=font, fill="#e0e4ed")
        else:
            draw.text((xpos, ypos), info, font=font, fill="#9db8e8")
    image.save(output, optimize=True)


def render_readme(snapshot, portrait):
    template = TEMPLATE.read_text(encoding="utf-8")
    activity = ["**Recent commits**", ""]
    for commit in snapshot.get("recent_commits", [])[:3]:
        activity.append(
            f"- [`{commit['sha']}`]({commit['url']}) "
            f"· {markdown_text(commit['repo'])} · {markdown_text(commit['message'])}"
        )
    if len(activity) == 2:
        activity.append("No public commits indexed.")
    return (template.replace("{{FETCH}}", '<img src="camfetch.png" alt="CamLZen terminal profile with colored ASCII portrait" width="100%">\n\n<details>\n<summary>Plain text / ASCII</summary>\n\n' + render_fetch(snapshot, portrait) + "\n\n</details>")
            .replace("{{ACTIVITY}}", "\n".join(activity))
            .replace("{{UPDATED}}", snapshot["generated_at"])
            .rstrip() + "\n")


def main():
    parser = argparse.ArgumentParser(description="Generate the public ASCII profile.")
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
    readme = render_readme(snapshot, portrait)
    render_color(snapshot, portrait, ROOT / "camfetch.png")
    README.write_text(readme, encoding="utf-8")
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Rendered {portrait.name} into README.md")


if __name__ == "__main__":
    main()
