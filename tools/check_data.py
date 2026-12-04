"""Validate the editable catalog before running the Lunet build."""

import re
import sys
import tomllib
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit


DATA = Path(__file__).resolve().parents[1] / "site" / ".lunet" / "data"
TEXT = {"title", "title_zh_hant", "title_ja", "title_en", "collaborator"}
FIELDS = TEXT | {"status", "episodes", "subtitle_url", "extra"}
GROUPS = {"done", "ongoing", "plan", "dead"}
TONES = {"bd", "done", "update", "sync", "ongoing", "plan", "dead"}
GUIDE_TEXT = ("license_heading", "storage_heading", "status_heading", "status_code", "status_note",
              "unpackaged", "feedback", "storage_intro", "package_types", "naming")
GUIDE_LISTS = ("notices", "license_terms", "package_name", "package_exceptions")
LINKS = ("storage", "packages", "issues", "form", "license", "readme", "downgit", "effects", "japanese")


def valid_link(value):
    if not isinstance(value, str) or any(c.isspace() or c in r'\<>"' or ord(c) < 32 for c in value):
        return False
    try:
        url = urlsplit(value)
        port = url.port
        return url.scheme in {"https", "http"} and bool(url.hostname) and url.username is None and port != 0
    except ValueError:
        return False


def compare_locales(base, mirror, errors, prefix=()):
    for key in sorted(base.keys() | mirror.keys()):
        path = (*prefix, key)
        where = ".".join(path)
        if key not in base or key not in mirror:
            errors.append(f"{where}: key missing from {'ui.toml' if key not in base else 'ui_hant.toml'}")
            continue
        a, b = base[key], mirror[key]
        if type(a) is not type(b):
            errors.append(f"{where}: locale types differ")
        elif isinstance(a, dict):
            compare_locales(a, b, errors, path)
        elif prefix == ("guide",) and key in GUIDE_LISTS and isinstance(a, list):
            if len(a) != len(b):
                errors.append(f"{where}: locale list lengths differ")
        elif path == ("links", "readme", "url"):
            # Each README has its own anchor and is validated separately.
            continue
        elif isinstance(a, list) or (prefix[:1] == ("status",) and key in {"tone", "group"}) or key == "url":
            if a != b:
                errors.append(f"{where}: locale metadata differs")
        elif not isinstance(a, str) or not a.strip() or not b.strip():
            errors.append(f"{where}: expected nonblank localized text")


def validate_guide(ui, name, errors):
    def require_text(value, key):
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{name} / {key}: expected nonblank localized text")

    for key in ("guide_title", "copyright"):
        require_text(ui.get(key), key)
    guide = ui.get("guide")
    if not isinstance(guide, dict):
        errors.append(f"{name} / guide: expected a table")
    else:
        for key in GUIDE_TEXT:
            require_text(guide.get(key), f"guide.{key}")
        for key in GUIDE_LISTS:
            items = guide.get(key)
            if not isinstance(items, list) or not items or any(not isinstance(item, str) or not item.strip() for item in items):
                errors.append(f"{name} / guide.{key}: expected nonblank localized list items")
    links = ui.get("links")
    if not isinstance(links, dict):
        errors.append(f"{name} / links: expected a table")
    else:
        for key in LINKS:
            link = links.get(key)
            if not isinstance(link, dict):
                errors.append(f"{name} / links.{key}: expected a link table")
                continue
            require_text(link.get("label"), f"links.{key}.label")
            if not valid_link(link.get("url")):
                errors.append(f"{name} / links.{key}.url: expected an HTTP(S) URL")


def load_vocabularies(errors):
    vocabularies = []
    for name in ("ui.toml", "ui_hant.toml"):
        with (DATA / name).open("rb") as stream:
            ui = tomllib.load(stream)
        vocabularies.append(ui)
        validate_guide(ui, name, errors)
        for key, status in ui["status"].items():
            for field, allowed in (("group", GROUPS), ("tone", TONES)):
                value = status.get(field) if isinstance(status, dict) else None
                if not isinstance(value, str) or value not in allowed:
                    errors.append(f"{name} / status.{key}.{field}: unknown value {value!r}")
    compare_locales(*vocabularies, errors)
    base = vocabularies[0]
    order = base["navigation_order"]
    navigation = base["navigation"]
    if not isinstance(order, list) or Counter(order) != Counter(navigation.keys()):
        errors.append("navigation_order: expected each navigation family exactly once")
    assignments = Counter(category for family in navigation.values() for category in family["categories"])
    for category in sorted(assignments.keys() | base["categories"].keys()):
        if category not in base["categories"] or assignments[category] != 1:
            errors.append(f"navigation: expected {category} exactly once in both categories and navigation")
    return base


def main():
    errors = []
    try:
        ui = load_vocabularies(errors)
    except (OSError, tomllib.TOMLDecodeError, KeyError) as error:
        print(f"Invalid catalog vocabulary: {error}", file=sys.stderr)
        return 1
    records = 0
    groups = 0
    for directory in ("seasons", "categories"):
        for path in sorted((DATA / directory).iterdir()):
            path_name = path.relative_to(DATA).as_posix()
            valid_group = (re.fullmatch(r"[0-9]{4}-(01|04|07|10)", path.stem)
                           if directory == "seasons" else path.stem in ui["categories"])
            if not path.is_file() or path.suffix != ".toml" or not valid_group:
                errors.append(f"{path_name}: invalid group filename")
                continue
            try:
                with path.open("rb") as stream:
                    document = tomllib.load(stream)
            except tomllib.TOMLDecodeError as error:
                errors.append(f"{path_name}: {error}")
                continue
            rows = document.get("project")
            if document.keys() != {"project"} or not isinstance(rows, list) or not rows:
                errors.append(f"{path_name}: expected one or more [[project]] entries")
                continue
            groups += 1
            for index, entry in enumerate(rows, 1):
                where = f"{path_name} / project #{index}"
                if not isinstance(entry, dict):
                    errors.append(f"{where}: expected a table")
                    continue
                records += 1
                for key in sorted((entry.keys() - FIELDS) | ({"title", "status"} - entry.keys())):
                    errors.append(f"{where} / {key}: missing or unsupported field")
                for key in sorted(TEXT & entry.keys()):
                    if not isinstance(entry[key], str) or not entry[key].strip():
                        errors.append(f"{where} / {key}: expected nonblank text")
                for key, allowed in (("status", ui["status"]), ("extra", ui["extras"])):
                    if key in entry and (not isinstance(entry[key], str) or entry[key] not in allowed):
                        errors.append(f"{where} / {key}: unknown value {entry[key]!r}")
                if "episodes" in entry and (type(entry["episodes"]) is not int or entry["episodes"] < 0):
                    errors.append(f"{where} / episodes: expected a nonnegative integer")
                if "subtitle_url" in entry and not valid_link(entry["subtitle_url"]):
                    errors.append(f"{where} / subtitle_url: expected an HTTP(S) URL")
    if not records:
        errors.append("No project records found")
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"Validated {records} project records in {groups} groups")
    return 0


if __name__ == "__main__":
    sys.exit(main())
