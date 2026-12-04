import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from shutil import copyfile


class TraditionalTitleTests(unittest.TestCase):
    def test_syncs_both_directories_and_skips_kana_and_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "tools" / "sync_hant_titles.py"
            script.parent.mkdir()
            copyfile(Path(__file__).resolve().parents[1] / "tools" / script.name, script)
            data = root / "site" / ".lunet" / "data"
            for group in ("seasons", "categories"):
                (data / group).mkdir(parents=True)
            (data / "seasons" / "2026-10.toml").write_text(
                '[[project]]\ntitle = \'台风 "后篇"\'\n'
                '[[project]]\ntitle = "续・终物语"\n'
                '[[project]]\ntitle = "少女の战场"\n'
                '[[project]]\ntitle = "ｶﾅ战场"\n'
                '[[project]]\ntitle = "干物妹"\ntitle_zh_hant = "乾物妹"\n'
                'title_ja = "ＡＢＣ ｶﾅ"\ntitle_en = "ABC カナ"\n'
                '[[project]]\ntitle = "Straße"\ntitle_en = "STRASSE"\n', encoding="utf-8")
            (data / "categories" / "movie.toml").write_text(
                '[[project]]\ntitle = "带着电脑"\n[[project]]\ntitle = \'台风 "后篇"\'\n', encoding="utf-8")
            output = data / "titles_zh_hant.toml"
            output.write_text('"obsolete" = "old"\n', encoding="utf-8")
            expected = {'台风 "后篇"': '颱風 "後篇"', '带着电脑': '帶著電腦', '续・终物语': '續・終物語'}
            for _ in range(2):
                result = subprocess.run([sys.executable, str(script)], capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                data = tomllib.loads(output.read_text(encoding="utf-8"))
                forms = data.get("normalized", {})
                self.assertEqual(forms.get("ＡＢＣ ｶﾅ"), "abc カナ")
                self.assertEqual(forms.get("ABC カナ"), "abc カナ")
                self.assertEqual(forms.get("Straße"), "strasse")
                self.assertEqual(forms.get("STRASSE"), "strasse")
                self.assertEqual(forms.get("乾物妹"), "乾物妹")
                self.assertEqual(data["translations"], expected)

    def test_missing_opencc_explains_how_to_install_it(self):
        script = Path(__file__).resolve().parents[1] / "tools" / "sync_hant_titles.py"
        result = subprocess.run([sys.executable, "-I", "-S", str(script)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn("python -m pip install -r tools/requirements.txt", result.stderr)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
