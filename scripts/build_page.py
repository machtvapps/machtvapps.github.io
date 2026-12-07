import argparse
import html
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

REQUIREMENT = re.compile(r"Requires Android TV (\d+(?:\.\d+)?) or later\.")
SITE = "https://machtvapps.github.io/"
MARKERS = {
    "<!-- app pills -->": 1,
    "<!-- app cards -->": 1,
    "<!-- app data -->": 1,
    "APP_NAMES": 3,
    "REPO_FINGERPRINT": 2,
}


@dataclass(frozen=True)
class Description:
    summary: str
    notes: list[str]
    features: list[tuple[str, str]]
    min_tv: str | None


def parse_metadata(text: str) -> tuple[str, str, str]:
    def field(pattern: str, key: str) -> str:
        match = re.search(pattern, text, re.M)
        if not match:
            raise ValueError(f"F-Droid metadata has no {key}")
        return match.group(1)

    owner_repo = field(r"^SourceCode: https://github\.com/(\S+?)/?$", "SourceCode")
    category = field(r"^Categories:\s*\n\s*- (.+?)\s*$", "Categories")
    license = field(r"^License: (\S+)\s*$", "License")
    return owner_repo, category, license


def parse_description(text: str) -> Description:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    notes, features, min_tv = [], [], None
    for paragraph in paragraphs[1:]:
        head, sep, body = paragraph.partition(": ")
        if sep and len(head.split()) <= 4:
            features.append((head, body[:1].upper() + body[1:]))
            continue
        match = REQUIREMENT.search(paragraph)
        if match:
            min_tv = match.group(1)
            paragraph = " ".join((paragraph[:match.start()] + paragraph[match.end():]).split())
        if paragraph:
            notes.append(paragraph)
    return Description(paragraphs[0] if paragraphs else "", notes, features, min_tv)


def join_names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


@dataclass(frozen=True)
class App:
    appid: str
    owner_repo: str
    name: str
    short: str
    description: Description
    category: str
    license: str
    version: str
    first_release: str
    shots: int

    @property
    def repo(self) -> str:
        return self.owner_repo.rsplit("/", 1)[-1]

    @property
    def apk_url(self) -> str:
        return f"https://github.com/{self.owner_repo}/releases/latest/download/{self.repo}-universal-release.apk"


def render_pill(app: App) -> str:
    e = html.escape
    return (
        f'<a class="pill" href="#{e(app.repo)}"><img src="img/{e(app.repo)}-icon.png" width="28" height="28" alt="">'
        f"{e(app.name)}</a>"
    )


def render_card(app: App) -> str:
    e = html.escape
    d = app.description
    repo = e(app.repo)
    meta = f'<span class="tag">{e(app.version)}</span> {e(app.category)} · {e(app.license)}'
    if d.min_tv:
        meta += f" · Android TV {e(d.min_tv)}+"
    parts = [
        f'  <article class="app" id="{repo}">',
        f'    <header class="app-head">',
        f'      <img class="app-icon" src="img/{repo}-icon.png" width="72" height="72" alt="">',
        f'      <div><h2>{e(app.name)}</h2><p class="meta">{meta}</p></div>',
        f"    </header>",
        f'    <p class="lede">{e(d.summary)}</p>',
    ]
    parts += [f'    <p class="req">{e(note)}</p>' for note in d.notes]
    if app.shots:
        parts.append('    <ul class="thumbs">')
        for n in range(1, app.shots + 1):
            alt = e(f"{app.name} screenshot {n}")
            src = f"img/{repo}-{n}.jpg"
            parts.append(
                f'      <li><button type="button" class="thumb" data-src="{src}" aria-label="View {alt}">'
                f'<img src="{src}" width="1920" height="1080" loading="lazy" alt="{alt}"></button></li>'
            )
        parts.append("    </ul>")
    parts.append(
        f'    <div class="install"><span class="label">App ID</span><code>{e(app.appid)}</code>'
        f'<button type="button" class="copy" hidden data-copy="{e(app.appid)}">copy</button>'
        f'<a class="link" href="https://github.com/{e(app.owner_repo)}">Source</a>'
        f'<a class="link" href="{e(app.apk_url)}">APK</a></div>'
    )
    if d.features:
        rows = "".join(f"<dt>{e(label)}</dt><dd>{e(body)}</dd>" for label, body in d.features)
        parts.append(f"    <details><summary>Features</summary><dl>{rows}</dl></details>")
    parts.append("  </article>")
    return "\n".join(parts)


def render_jsonld(apps: list[App]) -> str:
    def item(app: App) -> dict:
        min_tv = app.description.min_tv
        entry = {
            "@type": "SoftwareApplication",
            "name": app.name,
            "description": app.short,
            "operatingSystem": f"Android TV {min_tv} or later" if min_tv else "Android TV",
            "applicationCategory": "MultimediaApplication" if app.category == "Multimedia" else "UtilitiesApplication",
            "softwareVersion": app.version,
            "license": f"https://spdx.org/licenses/{app.license}",
            "url": f"{SITE}#{app.repo}",
            "downloadUrl": app.apk_url,
            "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
        }
        if app.shots:
            entry["screenshot"] = f"{SITE}img/{app.repo}-1.jpg"
        return entry

    data = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "itemListElement": [{"@type": "ListItem", "position": i, "item": item(a)} for i, a in enumerate(apps, 1)],
    }
    return json.dumps(data, indent=1, ensure_ascii=False).replace("<", r"\u003c")


def fill(template: str, values: dict[str, str], counts: dict[str, int]) -> str:
    for key, expected in counts.items():
        found = template.count(key)
        if found != expected:
            raise ValueError(f"{key}: expected {expected}, found {found}")
    pattern = re.compile("|".join(re.escape(key) for key in sorted(values, key=len, reverse=True)))
    return pattern.sub(lambda match: values[match.group(0)], template)


def release_info(owner_repo: str) -> tuple[str, str]:
    def gh(*args: str) -> str:
        return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout

    tag = json.loads(gh("release", "view", "--repo", owner_repo, "--json", "tagName"))["tagName"]
    releases = json.loads(gh("release", "list", "--repo", owner_repo, "--limit", "1000", "--json", "publishedAt"))
    return tag, min(r["publishedAt"] for r in releases)


def fastlane_dir(apps_dir: Path, appid: str) -> Path:
    return apps_dir / appid / "fastlane/metadata/android/en-US"


def screenshot_count(en: Path) -> int:
    count = 0
    while count < 4 and (en / f"images/tvScreenshots/{count + 1}.jpg").is_file():
        count += 1
    return count


def load_app(meta: Path, apps_dir: Path, release: Callable[[str], tuple[str, str]] = release_info) -> App:
    appid = meta.stem
    owner_repo, category, license = parse_metadata(meta.read_text(encoding="utf-8"))
    en = fastlane_dir(apps_dir, appid)
    version, first_release = release(owner_repo)
    return App(
        appid=appid,
        owner_repo=owner_repo,
        name=(en / "title.txt").read_text(encoding="utf-8").strip(),
        short=(en / "short_description.txt").read_text(encoding="utf-8").strip(),
        description=parse_description((en / "full_description.txt").read_text(encoding="utf-8")),
        category=category,
        license=license,
        version=version,
        first_release=first_release,
        shots=screenshot_count(en),
    )


def order(apps: list[App]) -> list[App]:
    return sorted(apps, key=lambda app: (app.first_release, app.name.casefold()))


def build(metadata_dir: Path, apps_dir: Path, site_dir: Path, fingerprint: str,
          release: Callable[[str], tuple[str, str]] = release_info) -> None:
    apps = order([load_app(meta, apps_dir, release) for meta in sorted(metadata_dir.glob("*.yml"))])
    img = site_dir / "img"
    img.mkdir(exist_ok=True)
    for app in apps:
        en = fastlane_dir(apps_dir, app.appid)
        shutil.copyfile(en / "images/icon.png", img / f"{app.repo}-icon.png")
        for n in range(1, app.shots + 1):
            shutil.copyfile(en / f"images/tvScreenshots/{n}.jpg", img / f"{app.repo}-{n}.jpg")
    page = site_dir / "index.html"
    page.write_text(fill(page.read_text(encoding="utf-8"), {
        "<!-- app pills -->": "\n".join(render_pill(app) for app in apps),
        "<!-- app cards -->": "\n".join(render_card(app) for app in apps),
        "<!-- app data -->": render_jsonld(apps),
        "APP_NAMES": html.escape(join_names([app.name for app in apps])),
        "REPO_FINGERPRINT": fingerprint,
    }, MARKERS), encoding="utf-8")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Fill the page with every app in the F-Droid metadata.")
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--apps", type=Path, required=True)
    parser.add_argument("--site", type=Path, required=True)
    parser.add_argument("--fingerprint", required=True)
    args = parser.parse_args(argv)
    build(args.metadata, args.apps, args.site, args.fingerprint)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
