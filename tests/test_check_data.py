import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from shutil import copyfile


class CatalogValidationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        tools = root / "tools"
        tools.mkdir()
        self.validator = tools / "check_data.py"
        copyfile(Path(__file__).resolve().parents[1] / "tools" / "check_data.py", self.validator)
        data = root / "site" / ".lunet" / "data"
        self.seasons = data / "seasons"
        self.seasons.mkdir(parents=True)
        (data / "categories").mkdir()
        self.vocab = data / "ui.toml"
        self.mirror = data / "ui_hant.toml"
        source_labels = (Path(__file__).resolve().parents[1] / "site/.lunet/data/ui.toml").read_text(encoding="utf-8")
        self.labels = ('navigation_order = ["tv"]\nguide_title = "Notes"\ncopyright = "License"\n'
                       '[navigation.tv]\ncategories = ["movie"]\n'
                       '[categories]\nmovie = "Films"\n[status]\n'
                       'Done = { label = "Done", group = "done", tone = "done" }\n[extras]\n'
                       + source_labels[source_labels.index("[links]"):])
        for path in (self.vocab, self.mirror):
            path.write_text(self.labels, encoding="utf-8")

    def validate(self):
        return subprocess.run(
            [sys.executable, "-B", str(self.validator)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
        )

    def test_accepts_and_counts_records_without_ids_even_with_duplicate_titles(self):
        (self.seasons / "2026-01.toml").write_text(
            '[[project]]\ntitle = "Same title"\nstatus = "Done"\n\n'
            '[[project]]\ntitle = "Same title"\nstatus = "Done"\n'
            'title_zh_hant = "別名"\nsubtitle_url = "https://example.org/subtitles"\n',
            encoding="utf-8",
        )

        result = self.validate()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "Validated 2 project records in 1 groups")

    def test_still_rejects_missing_title_unknown_status_and_invalid_url(self):
        (self.seasons / "2026-01.toml").write_text(
            '[[project]]\nstatus = "Unknown"\nsubtitle_url = "not a URL"\n',
            encoding="utf-8",
        )

        result = self.validate()

        self.assertEqual(result.returncode, 1)
        self.assertIn("title: missing or unsupported field", result.stderr)
        self.assertIn("status: unknown value", result.stderr)
        self.assertIn("subtitle_url: expected an HTTP(S) URL", result.stderr)

    def test_rejects_blank_traditional_title(self):
        (self.seasons / "2026-04.toml").write_text(
            '[[project]]\ntitle = "A"\nstatus = "Done"\ntitle_zh_hant = " "\n', encoding="utf-8")
        result = self.validate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("title_zh_hant: expected nonblank text", result.stderr)

    def test_checks_nested_mirror_keys_in_both_directions(self):
        self.mirror.write_text(self.labels.replace('label = "Done"', 'name = "完成"'), encoding="utf-8")
        result = self.validate()
        self.assertIn("status.Done.label", result.stderr)
        self.assertIn("status.Done.name", result.stderr)

    def test_rejects_invalid_and_divergent_status_metadata(self):
        self.vocab.write_text(self.labels.replace('group = "done"', 'group = "typo"'), encoding="utf-8")
        self.mirror.write_text(self.labels.replace('tone = "done"', 'tone = "unknown"'), encoding="utf-8")
        result = self.validate()
        self.assertIn("ui.toml / status.Done.group", result.stderr)
        self.assertIn("ui_hant.toml / status.Done.tone", result.stderr)
        self.mirror.write_text(self.labels.replace('tone = "done"', 'tone = "bd"'), encoding="utf-8")
        self.assertIn("status.Done.tone", self.validate().stderr)

    def test_rejects_categories_missing_from_navigation_or_listed_twice(self):
        for categories in ('[]', '["movie", "movie"]'):
            with self.subTest(categories=categories):
                for path in (self.vocab, self.mirror):
                    path.write_text(self.labels.replace('categories = ["movie"]', 'categories = ' + categories), encoding="utf-8")
                self.assertIn("navigation: expected movie exactly once", self.validate().stderr)

    def test_accepts_translated_guide_lists_and_readme_urls(self):
        (self.seasons / "2026-01.toml").write_text('[[project]]\ntitle = "A"\nstatus = "Done"\n', encoding="utf-8")
        self.mirror.write_text(self.labels.replace("#注意事项", "/blob/master/README_ZH-HANT.md#注意事項")
                               .replace("合作作品会标注合作字幕组，感谢各合作组。", "合作作品會標註合作字幕組，感謝各合作組。"),
                               encoding="utf-8")

        result = self.validate()

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_rejects_guide_content_missing_from_both_locales_or_bad_links(self):
        for path in (self.vocab, self.mirror):
            path.write_text(self.labels.replace('license_heading = "字幕授权"\n', '')
                            .replace('url = "https://downgit.github.io/"', 'url = "not a URL"'), encoding="utf-8")
        result = self.validate()
        self.assertEqual(result.returncode, 1)
        self.assertIn("guide.license_heading: expected nonblank localized text", result.stderr)
        self.assertIn("links.downgit.url: expected an HTTP(S) URL", result.stderr)

    def test_rejects_guide_lists_with_blank_items_or_mismatched_length(self):
        self.mirror.write_text(self.labels.replace('  "合作作品会标注合作字幕组，感谢各合作组。",\n', '')
                               .replace('  "本组字幕一般为简繁中文字幕，中日双语字幕会另行标注。",', '  " ",'),
                               encoding="utf-8")
        result = self.validate()
        self.assertIn("guide.notices: expected nonblank localized list items", result.stderr)
        self.assertIn("guide.notices: locale list lengths differ", result.stderr)

    def test_rejects_an_empty_catalog(self):
        result = self.validate()

        self.assertEqual(result.returncode, 1)
        self.assertIn("No project records found", result.stderr)


if __name__ == "__main__":
    unittest.main()
