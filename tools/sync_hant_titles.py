"""Build Traditional Chinese titles and Unicode comparison keys for the catalog."""

import json
import re
import sys
import tempfile
import tomllib
import unicodedata
from pathlib import Path


DATA = Path(__file__).resolve().parents[1] / "site" / ".lunet" / "data"
KANA = re.compile(r"[\u3041-\u309f\u30a1-\u30fa\u30fc-\u30ff\u31f0-\u31ff\uff66-\uff9f]")


def quote(text):
    return json.dumps(text, ensure_ascii=False).replace("\x7f", r"\u007f")


def main():
    try:
        from opencc import OpenCC
    except ImportError:
        print("OpenCC is required. Run python -m pip install -r tools/requirements.txt", file=sys.stderr)
        return 1

    converter = OpenCC("s2tw")
    titles = {}
    normalized = {}
    kana = overrides = records = 0
    for directory in ("seasons", "categories"):
        for path in sorted((DATA / directory).glob("*.toml")):
            with path.open("rb") as stream:
                entries = tomllib.load(stream)["project"]
            for entry in entries:
                records += 1
                title = traditional = entry["title"]
                if "title_zh_hant" in entry:
                    traditional = entry["title_zh_hant"]
                    overrides += 1
                elif KANA.search(title):
                    kana += 1
                else:
                    traditional = converter.convert(title)
                    if traditional != title:
                        titles[title] = traditional
                for value in (title, traditional, entry.get("title_ja"), entry.get("title_en")):
                    if value is not None:
                        normalized[value] = unicodedata.normalize("NFKC", value).casefold()

    # Replace only after the complete map is written, including on concurrent builds.
    output = DATA / "titles_zh_hant.toml"
    with tempfile.NamedTemporaryFile(dir=DATA, suffix=".tmp", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        content = "\n".join(f"[{name}]\n" + "".join(f"{quote(key)} = {quote(values[key])}\n" for key in sorted(values))
                            for name, values in (("translations", titles), ("normalized", normalized)))
        temporary.write_text(content, encoding="utf-8", newline="\n")
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Scanned {records} records: wrote {len(titles)} titles, skipped {kana} kana titles and {overrides} overrides")


if __name__ == "__main__":
    sys.exit(main())
