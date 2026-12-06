"""Run against the current Lunet build with `python tests/browser_catalog.py`."""

import json
import os
import re
import threading
import tomllib
import unittest
from collections import Counter
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright


SITE = Path(__file__).resolve().parents[1] / "site" / ".lunet"
MULTI_TAG_ROW = '.entry[data-title-hans="超超超超超喜欢你的100个女朋友"]'


class StaticFiles(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class CatalogBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        output = SITE / "build" / "www"
        if not (output / "index.html").is_file():
            raise FileNotFoundError("Build the catalog with Lunet before running browser checks")
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(StaticFiles, directory=output))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(thread.join, 5)
        cls.addClassCleanup(server.shutdown)
        cls.url = f"http://127.0.0.1:{server.server_port}/"
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch()
        cls.addClassCleanup(cls.browser.close)
        cls.records = []
        for folder, prefix in (("seasons", "season"), ("categories", "category")):
            for path in (SITE / "data" / folder).glob("*.toml"):
                for entry in tomllib.loads(path.read_text(encoding="utf-8"))["project"]:
                    cls.records.append((f"{prefix}-{path.stem}", entry))
        cls.vocabulary = tomllib.loads((SITE / "data" / "ui.toml").read_text(encoding="utf-8"))
        cls.vocabulary_hant = tomllib.loads((SITE / "data" / "ui_hant.toml").read_text(encoding="utf-8"))
        # The generator is optional for a direct build, which then falls back to the original titles.
        generated = SITE / "data" / "titles_zh_hant.toml"
        cls.generated_titles = tomllib.loads(generated.read_text(encoding="utf-8")).get("translations", {}) \
            if generated.is_file() else {}

    def traditional_title(self, japanese_title):
        """Title a row with this Japanese alias shows under zh-Hant."""
        entry = next(entry for _, entry in self.records if entry.get("title_ja") == japanese_title)
        return entry.get("title_zh_hant") or self.generated_titles.get(entry["title"], entry["title"])

    def open_page(self, width=1440, height=900, javascript=True, query="", motion="reduce",
                  locale="zh-CN", color_scheme="light", deferred=True, storage=None, device_scale_factor=1):
        context = self.browser.new_context(viewport={"width": width, "height": height}, locale=locale,
                                           java_script_enabled=javascript, reduced_motion=motion,
                                           color_scheme=color_scheme, device_scale_factor=device_scale_factor)
        if storage:
            context.add_init_script(f"""for (const [key, value] of Object.entries({json.dumps(storage)}))
              if (!localStorage.getItem('catalog-' + key)) localStorage.setItem('catalog-' + key, value);""")
        if not deferred:
            context.route("**/catalog.js", lambda route: route.fulfill(body=""))
        self.addCleanup(context.close)
        page = context.new_page()
        page.set_default_timeout(4000)
        errors, remote = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda r: remote.append(r.url)
                if urlsplit(r.url).scheme in {"http", "https"} and not r.url.startswith(self.url) else None)
        self.addCleanup(self.assertEqual, errors, [], "JavaScript errors")
        self.addCleanup(self.assertEqual, remote, [], "Remote asset requests")
        page.goto(self.url + query)
        if javascript and deferred:
            expect(page.locator("html")).to_have_class(re.compile(r"\benhanced\b"))
        return page

    def choose(self, page, key, value):
        page.locator(f'[data-option="{key}"][value={json.dumps(value)}]:visible').click()

    def assert_results(self, page, predicate):
        expected = Counter(group for group, entry in self.records if predicate(entry))
        count = sum(expected.values())
        expect(page.locator(".toolbar [data-result-count]")).to_have_text(str(count))
        self.assertEqual(page.locator(".entry:visible").count(), count)
        self.assertEqual(page.locator(".catalog-group:visible").count(), len(expected))
        actual = page.locator(".nav-link").evaluate_all("links => links.map(a => [a.hash.slice(1), Number(a.querySelector('small').textContent)])")
        self.assertEqual(dict(actual), {group: expected[group] for group, _ in self.records})
        self.assertEqual(page.locator('.nav-link[aria-disabled="true"]').count(), len(actual) - len(expected))

    def assert_no_horizontal_overflow(self, page, width):
        # Chromium's root clientWidth can include the reserved scrollbar gutter.
        scroll, layout = page.locator("html").evaluate("root => [root.scrollWidth, root.offsetWidth]")
        if width >= 960:
            self.assertEqual(scroll, layout)
            self.assertLessEqual(scroll, width)
        else:
            self.assertEqual(scroll, width)

    def assert_focus_ring_fits(self, control, container):
        control.focus()
        expect(control).to_have_css("outline-style", "solid")
        clearance = control.evaluate("""(el, selector) => {
            const rect = el.getBoundingClientRect();
            const box = el.closest(selector);
            const bounds = box.getBoundingClientRect();
            const style = getComputedStyle(box);
            return {
                left: rect.left - bounds.left - parseFloat(style.borderLeftWidth),
                right: bounds.right - rect.right - parseFloat(style.borderRightWidth),
                top: rect.top - bounds.top - parseFloat(style.borderTopWidth),
                bottom: bounds.bottom - rect.bottom - parseFloat(style.borderBottomWidth),
            };
        }""", container)
        self.assertGreaterEqual(min(clearance.values()), 4, f"Focus ring clearance in {container}: {clearance}")

    def test_active_filter_chip_focus_ring_fits(self):
        page = self.open_page(query="?group=done")
        chip = page.locator('.active-filters .chip[data-remove="group"]')
        self.assert_focus_ring_fits(chip, ".active-filters")

    def test_mobile_active_filters_scroll_without_page_overflow(self):
        query = "long-search-term-" * 12
        page = self.open_page(width=320, height=740, query=f"?q={query}&group=done&sub=yes&production=joint")
        filters = page.locator(".active-filters")
        expect(filters.locator(".chip")).to_have_count(4)
        content_width, viewport_width = filters.evaluate("el => [el.scrollWidth, el.clientWidth]")
        self.assertGreater(content_width, viewport_width)
        self.assert_no_horizontal_overflow(page, 320)

    def test_combined_facets_chips_url_and_localization(self):
        page = self.open_page(query="?source=shared")
        self.assert_results(page, lambda e: True)
        self.choose(page, "group", "done")
        self.choose(page, "status", "BD ver. Done")
        expect(page.locator('.chip[data-remove="group"]')).to_have_count(0)
        self.choose(page, "sub", "yes")
        self.choose(page, "language", "bilingual")
        self.choose(page, "production", "joint")
        self.choose(page, "partner", "Airota")
        search = page.locator("[data-search]:visible")
        search.fill("ＡＩＲＯＴＡ")

        def match(entry):
            return (entry["status"] == "BD ver. Done" and entry.get("extra") == "JPCH"
                    and entry.get("collaborator") == "Airota" and entry.get("subtitle_url"))

        self.assert_results(page, match)
        expect(page.locator(".entry:visible .state").first).to_have_text(
            self.vocabulary["status"]["BD ver. Done"]["label"])
        shared = page.url
        self.assertEqual(parse_qs(urlsplit(shared).query)["source"], ["shared"])
        self.choose(page, "lang", "zh-Hant")
        self.assertEqual(page.url, shared)
        self.assert_results(page, match)
        expect(page.locator(".group-nav")).to_contain_text("動畫電影 / OVA", use_inner_text=True)
        expect(page.locator(".entry:visible .state").first).to_have_text(
            self.vocabulary_hant["status"]["BD ver. Done"]["label"])
        expect(page.locator(".entry:visible .title").filter(has_text="魔法少女奈")).to_contain_text("奈葉", use_inner_text=True)
        expect(page.locator("[data-control=language]")).to_have_attribute("aria-label", "字幕語言")
        page.reload()
        expect(search).to_have_value("ＡＩＲＯＴＡ")
        self.assert_results(page, match)
        expect(page.locator("html")).to_have_attribute("lang", "zh-Hant")
        page.locator('.chip[data-remove="production"]').click()
        self.assertNotIn("partner", parse_qs(urlsplit(page.url).query))
        page.locator('.chip[data-remove="q"]').click()
        self.assert_results(page, lambda e: e["status"] == "BD ver. Done" and e.get("extra") == "JPCH" and e.get("subtitle_url"))
        page.locator(".toolbar [data-reset]").click()
        self.assert_results(page, lambda e: True)
        self.assertEqual(parse_qs(urlsplit(page.url).query), {"source": ["shared"]})

    def test_fine_statuses_language_link_and_partner_choices(self):
        page = self.open_page()
        toggle = page.locator("[data-show-status]")
        options = page.locator("#status-options")
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(options).to_be_hidden()
        self.choose(page, "group", "done")
        expect(toggle).to_be_hidden()
        self.assertEqual(options.locator("button:visible").evaluate_all("buttons => buttons.map(button => button.value)"),
                         ["Update Done", "Web ver. Done", "BD ver. Done"])
        self.choose(page, "status", "Update Done")
        expect(page.locator('.chip[data-remove="group"]')).to_have_count(0)
        page.locator('.chip[data-remove="status"]').click()
        expect(page.locator('.chip[data-remove="group"]')).to_have_text("已完成")
        self.assert_results(page, lambda e: e["status"] in {"Update Done", "Web ver. Done", "BD ver. Done"})
        self.choose(page, "status", "Update Done")
        self.choose(page, "group", "plan")
        expect(options.locator("button:visible")).to_have_count(2)
        self.assert_results(page, lambda e: e["status"] in {"ToDo", "Maybe"})
        self.choose(page, "group", "all")
        expect(options).to_be_hidden()
        toggle.click()
        expect(toggle).to_have_attribute("aria-expanded", "true")
        for status in ("ToDo", "Maybe", "Sync Update", "In Production", "Update Done", "Web ver. Done", "BD ver. Done", "Maybe Dead", "Dead"):
            with self.subTest(status=status):
                self.choose(page, "status", status)
                self.assert_results(page, lambda e: e["status"] == status)
                self.choose(page, "status", status)
        self.choose(page, "status", "Update Done")
        self.choose(page, "status", "Dead")
        expect(page.locator('[data-control="sub"] button')).to_have_text(["全部", "外挂字幕", "暂未公开"], use_inner_text=True)
        self.choose(page, "sub", "no")
        self.choose(page, "lang", "zh-Hant")
        expect(page.locator('[data-control="sub"] button')).to_have_text(["全部", "外掛字幕", "暫未公開"], use_inner_text=True)
        self.choose(page, "language", "chinese")
        self.choose(page, "production", "joint")
        self.choose(page, "partner", "Airota")
        self.choose(page, "partner", "PCSUB")
        self.assert_results(page, lambda e: e["status"] in {"Dead", "Update Done"} and not e.get("extra")
                            and not e.get("subtitle_url") and e.get("collaborator") in {"Airota", "PCSUB"})
        page.locator(".toolbar [data-reset]").click()
        self.choose(page, "production", "solo")
        self.assert_results(page, lambda e: "collaborator" not in e)
        expect(page.locator('.state[title], .state[data-note], [data-option="status"][title],'
                            ' [data-option="status"][data-note]')).to_have_count(0)

    def test_multiline_deduplicates_names_and_only_expands_clipped_rows(self):
        page = self.open_page(storage={"density": "double"})
        expect(page.locator("html")).to_have_attribute("data-density", "multi")
        self.assertEqual(page.evaluate("localStorage.getItem('catalog-density')"), "multi")
        expect(page.get_by_role("button", name="多行")).to_have_attribute("aria-pressed", "true")
        urahara = page.locator('.entry[data-title-hans="URAHARA"]')
        slow_start = page.locator('.entry[data-title-hans="Slow Start"]')
        liar_game = page.locator(".entry").filter(has=page.get_by_text("LIAR GAME", exact=True))
        frieren = page.locator('.entry[data-title-hans="葬送的芙莉莲"]')
        expect(urahara.locator(".alias")).to_have_count(0)
        expect(urahara.locator(".expand-toggle")).to_be_hidden()
        expect(slow_start.locator(".alias")).to_have_text(["スロウスタート"])
        expect(liar_game.locator(".alias")).to_have_text(["LIAR GAME"])
        expect(frieren.locator(".alias")).to_have_text(["葬送のフリーレン", "Sousou no Frieren"])
        expect(frieren.locator(".expand-toggle")).to_be_hidden()
        boxes = [frieren.locator(selector).bounding_box() for selector in (".title", ".alias-ja", ".alias-en")]
        self.assertLessEqual(boxes[0]["y"] + boxes[0]["height"], boxes[1]["y"] + 1)
        self.assertLessEqual(boxes[1]["y"] + boxes[1]["height"], boxes[2]["y"] + 1)
        self.choose(page, "density", "single")
        expect(frieren.locator(".expand-toggle")).to_be_visible()
        expect(frieren.locator(".alias-ja")).to_be_hidden()
        expect(urahara.locator(".expand-toggle")).to_be_hidden()
        self.choose(page, "density", "multi")
        expect(frieren.locator(".expand-toggle")).to_be_hidden()
        page.set_viewport_size({"width": 320, "height": 740})
        search = page.locator("[data-search]:visible")
        search.fill("Josee、老虎和鱼")
        row = page.locator('#category-live-action .entry[data-title-hans="Josee、老虎和鱼"]')
        clipped = row.locator(".alias-en")
        expect(row).to_be_visible()
        self.assertTrue(clipped.evaluate("el => el.scrollWidth > el.clientWidth"))
        toggle = row.get_by_role("button", name="Josee、老虎和鱼", exact=True)
        expect(toggle).to_be_visible()
        expect(toggle).to_have_attribute("aria-expanded", "false")
        toggle.scroll_into_view_if_needed()
        bounds = toggle.bounding_box()
        # The enlarged hit area extends above and to the left of the visible chevron.
        page.mouse.click(bounds["x"] - 6, bounds["y"] - 2)
        expect(toggle).to_have_attribute("aria-expanded", "true")
        self.assertFalse(clipped.evaluate("el => el.scrollWidth > el.clientWidth"))
        toggle.press("Enter")
        expect(toggle).to_have_attribute("aria-expanded", "false")
        page.set_viewport_size({"width": 1440, "height": 900})
        expect(row.locator(".expand-toggle")).to_be_hidden()

    def test_motion_follows_the_reduced_motion_preference(self):
        for motion, duration, animation in (("no-preference", "0.15s", "guide-in"), ("reduce", "0s", "none")):
            with self.subTest(motion=motion):
                page = self.open_page(motion=motion)
                expect(page.locator('.nav-link[href="#season-2026-07"]')).to_have_css(
                    "transition-duration", re.compile(rf"^{re.escape(duration)}"))
                expect(page.locator(".backdrop")).to_have_css(
                    "animation-name", "backdrop-in" if motion == "no-preference" else "none")
                dialog = page.locator("#catalog-guide")
                expect(dialog).to_have_css("animation-name", "none")
                page.locator("footer [data-guide-open]:visible").click()
                expect(dialog).to_have_css("animation-name", animation)
                page.close()

    def test_single_line_chevron_follows_hover_and_focus(self):
        page = self.open_page(storage={"density": "single"})
        row = page.locator('.entry[data-title-hans="葬送的芙莉莲"]')
        toggle = row.locator(".expand-toggle")
        row.scroll_into_view_if_needed()
        page.mouse.move(5, 5)
        expect(toggle).to_have_css("opacity", "0")
        row.hover()
        expect(toggle).to_have_css("opacity", "1")
        page.mouse.move(5, 5)
        toggle.focus()
        expect(toggle).to_have_css("opacity", "1")
        toggle.press("Enter")
        expect(toggle).to_have_attribute("aria-expanded", "true")
        page.mouse.move(5, 5)
        expect(toggle).to_have_css("opacity", "1")

    def test_title_drag_selects_text_in_both_densities(self):
        name = "葬送的芙莉莲"
        for density in ("multi", "single"):
            with self.subTest(density=density):
                page = self.open_page(query=f"?q={name}", storage={"density": density})
                row = page.locator(f'.entry[data-title-hans="{name}"]')
                aliases = row.locator(".aliases")
                if density == "multi":
                    expect(aliases).to_be_visible()
                else:
                    expect(aliases).to_be_hidden()
                title = row.locator(".title-text")
                expect(title.locator("mark.hit:visible")).to_have_text(name)
                title.scroll_into_view_if_needed()
                start, end, y = title.evaluate("""el => {
                  const walker = document.createTreeWalker(el.querySelector('.sc') ?? el, NodeFilter.SHOW_TEXT);
                  const node = walker.nextNode();
                  const range = document.createRange();
                  range.setStart(node, 1);
                  range.setEnd(node, 5);
                  const { left, right, top, height } = range.getBoundingClientRect();
                  return [left + 2, right - 2, top + height / 2];
                }""")
                page.mouse.move(start, y)
                page.mouse.down()
                page.mouse.move(end, y, steps=8)
                page.mouse.up()
                self.assertEqual(page.evaluate("window.getSelection().toString()"), "送的芙莉")
                expect(row).not_to_have_class(re.compile(r"\bexpanded\b"))
                if density == "single":
                    expect(aliases).to_be_hidden()

    def test_title_double_click_selects_text_without_expanding(self):
        name = "葬送的芙莉莲"
        page = self.open_page(query=f"?q={name}", storage={"density": "single"})
        page.clock.install()
        row = page.locator(f'.entry[data-title-hans="{name}"]')
        aliases = row.locator(".aliases")
        expect(aliases).to_be_hidden()
        row.locator(".title-text mark.hit:visible").dblclick()
        page.clock.fast_forward(1000)
        selection = page.evaluate("window.getSelection().toString()")
        self.assertTrue(selection, "Double-click did not select title text")
        self.assertIn(selection, name)
        expect(aliases).to_be_hidden()

    def test_density_search_and_title_expansion(self):
        page = self.open_page()
        rows_in_view = """() => [...document.querySelectorAll('.entry')].filter(row => {
          const r = row.getBoundingClientRect(); return r.height && r.top >= 0 && r.bottom <= innerHeight;
        }).length"""
        multi_count = page.evaluate(rows_in_view)
        self.choose(page, "density", "single")
        single_count = page.evaluate(rows_in_view)
        self.assertGreaterEqual(single_count, 20)
        self.assertGreater(single_count, multi_count)
        page.keyboard.press("/")
        search = page.locator("[data-search]:visible")
        expect(search).to_be_focused()
        search.fill("Butai Yagate")
        row = page.locator(".entry:visible")
        expect(row).to_have_count(1)
        expect(row.locator(".aliases")).to_be_visible()
        expect(row.locator(".aliases [lang=en]")).to_contain_text("Butai Yagate")
        search.fill("舞台「やがて君になる」")
        expect(row.locator(".aliases [lang=ja]")).to_be_visible()
        search.fill("乾物妹")
        expect(row).to_have_count(1)
        expect(row.locator(".title")).to_contain_text("干物妹", use_inner_text=True)
        expect(row.locator(".aliases")).to_be_hidden()
        row.locator(".title-text").click()
        expect(row.locator(".expand-toggle")).to_have_attribute("aria-expanded", "true")
        expect(row.locator(".aliases")).to_be_visible()
        self.choose(page, "lang", "zh-Hant")
        expect(row.locator(".title")).to_contain_text("乾物妹", use_inner_text=True)
        search.fill("薬屋のひとりごと 3期")
        expect(row.locator(".aliases [lang=ja]")).to_contain_text("薬屋のひとりごと 3期 クール1")
        expect(row.locator(".title")).to_contain_text(
            self.traditional_title("薬屋のひとりごと 3期 クール1"), use_inner_text=True)
        search.fill("!no matching project!")
        expect(page.locator("[data-empty]")).to_be_visible()
        page.keyboard.press("Escape")
        expect(search).to_have_value("")
        self.assert_results(page, lambda e: True)
        page.reload()
        expect(page.locator("html")).to_have_attribute("data-density", "single")

    def test_search_highlight_follows_language_and_clears(self):
        page = self.open_page(query="?lang=zh-Hans", storage={"density": "single"})
        search = page.locator("[data-search]:visible")
        row = page.locator(MULTI_TAG_ROW)
        search.fill("１００")
        expect(row.locator(".title-text mark.hit:visible")).to_have_text("100")

        search.fill("乾物妹")
        title = page.locator(".entry:visible .title-text")
        expect(title).to_contain_text("干物妹", use_inner_text=True)
        expect(title.locator("mark.hit:visible")).to_have_count(0)
        self.choose(page, "lang", "zh-Hant")
        expect(title.locator("mark.hit:visible")).to_have_text("乾物妹")
        self.choose(page, "lang", "zh-Hans")
        expect(title.locator("mark.hit")).to_have_count(0)

        search.fill("ＢＵＴＡＩ ｙａｇａｔｅ")
        alias = page.locator("#category-stage .alias-en")
        expect(alias.locator("mark.hit")).to_have_text("Butai Yagate")
        expect(alias).to_be_visible()
        search.fill("")
        expect(page.locator("mark.hit")).to_have_count(0)
        expect(alias).to_have_text("Butai Yagate Kimi Ni Naru")
        self.assert_results(page, lambda e: True)

    def test_highlight_preserves_ligatures_voicing_and_non_bmp_text(self):
        page = self.open_page()
        alias = page.locator("#category-stage .alias-en")
        original = "Butai Yagate Kimi Ni Naru"
        source = "𠮷 ﬁ ﾃﾞ"

        def replace_alias(route):
            response = route.fetch()
            markup = response.text()
            route.fulfill(response=response, body=markup.replace(f">{original}</span>", f">{source}</span>", 1))

        page.route(self.url, replace_alias)
        page.reload()
        expect(alias).to_have_text(source)
        search = page.locator("[data-search]:visible")
        for query, expected in (("𠮷", "𠮷"), ("f", "ﬁ"), ("デ", "ﾃﾞ")):
            with self.subTest(query=query):
                search.fill(query)
                expect(alias.locator("mark.hit")).to_have_text(expected)
                expect(alias).to_have_text(source)

    def test_browser_language_and_url_override_at_first_paint(self):
        for locale, query, storage, expected in (
            ("zh-TW", "", None, "zh-Hant"),
            ("zh-HK", "?lang=invalid", None, "zh-Hant"),
            ("zh-TW", "?lang=zh-Hans", {"lang": "zh-Hant"}, "zh-Hans"),
            ("zh-TW", "", {"lang": "zh-Hans"}, "zh-Hans"),
            ("en-US", "?lang=zh-Hant", None, "zh-Hant"),
            ("en-US", "", None, "zh-Hans"),
        ):
            with self.subTest(locale=locale, query=query, storage=storage):
                page = self.open_page(query=query, locale=locale, storage=storage, deferred=False)
                heading = "字幕項目目錄" if expected == "zh-Hant" else "字幕项目目录"
                expect(page.locator("html")).to_have_attribute("lang", expected)
                expect(page.locator("h1")).to_have_text(heading, use_inner_text=True)
                self.assertTrue(page.title().startswith(heading))
                page.close()

    def test_no_javascript_mobile_toolbar_does_not_stick(self):
        page = self.open_page(375, 812, javascript=False)
        toolbar = page.locator(".toolbar")
        expect(toolbar).not_to_have_css("position", "sticky")
        page.locator('a[href="#season-2026-07"]').click()
        expect(page.locator("#season-2026-07 h3")).to_be_in_viewport()
        expect(toolbar).not_to_be_in_viewport()

    def test_theme_language_and_density_before_deferred_script(self):
        page = self.open_page()
        root = page.locator("html")
        theme_color = page.locator('meta[name="theme-color"]')
        expect(theme_color).to_have_attribute("content", "#f6f2ec")
        expect(page.locator('link[rel="icon"]')).to_have_attribute("href", re.compile(r"^data:image/svg\+xml,"))
        page.emulate_media(color_scheme="dark")
        expect(root).to_have_attribute("data-theme", "dark")
        expect(theme_color).to_have_attribute("content", "#14110f")
        self.choose(page, "theme", "light")
        expect(root).to_have_css("background-color", "rgb(246, 242, 236)")
        expect(theme_color).to_have_attribute("content", "#f6f2ec")
        self.choose(page, "theme", "dark")
        page.emulate_media(color_scheme="light")
        expect(root).to_have_css("background-color", "rgb(20, 17, 15)")
        expect(theme_color).to_have_attribute("content", "#14110f")
        self.choose(page, "lang", "zh-Hant")
        self.choose(page, "density", "single")
        page.route("**/catalog.js", lambda route: route.fulfill(body=""))
        page.reload()
        expect(root).to_have_attribute("data-theme", "dark")
        expect(theme_color).to_have_attribute("content", "#14110f")
        expect(root).to_have_attribute("data-density", "single")
        expect(page.locator("h1")).to_have_text("字幕項目目錄", use_inner_text=True)
        page.unroute("**/catalog.js")
        page.reload()
        self.choose(page, "theme", "auto")
        expect(root).to_have_attribute("data-theme", "light")
        expect(theme_color).to_have_attribute("content", "#f6f2ec")
        page.emulate_media(color_scheme="dark")
        expect(root).to_have_attribute("data-theme", "dark")
        expect(theme_color).to_have_attribute("content", "#14110f")

    def test_desktop_navigation_and_links(self):
        page = self.open_page(motion="no-preference")
        self.assertEqual(page.locator(".sidebar").bounding_box()["width"], 280)
        expect(page.locator(".nav-family h3")).to_have_text(["动画 TV", "动画电影 / OVA", "其他"], use_inner_text=True)
        expect(page.locator(".year-links:visible strong")).to_have_text([str(year) for year in range(2026, 2016, -1)])
        october = page.locator('.nav-link[href="#season-2026-10"]')
        expect(october.locator("span")).to_have_text("10月")
        expect(october.locator("small")).to_have_css("border-radius", "999px")
        expect(october).to_have_attribute("title", re.compile(r"^2026 年 10 月 · \d+ 条作品$"))
        # Season cells are borderless until hovered or current.
        july = page.locator('.nav-link[href="#season-2026-07"]')
        expect(july).to_have_css("border-top-color", "rgba(0, 0, 0, 0)")
        july.hover()
        expect(july).to_have_css("border-top-color", "rgb(208, 196, 179)")
        expect(october).to_have_css("border-top-color", "rgb(230, 199, 176)")
        targets = page.locator(".nav-link").evaluate_all("links => links.map(a => a.hash.slice(1))")
        self.assertEqual(targets, page.locator(".catalog-group").evaluate_all("groups => groups.map(g => g.id)"))
        self.assertEqual(targets[-6:], ["category-tv-old", "category-movie", "category-ova-tv", "category-ova-original",
                                       "category-live-action", "category-stage"])
        link = page.locator('.nav-link[href="#season-2017-01"]')
        # Capture the state synchronously after activation to distinguish an instant jump from a smooth scroll.
        y, current, animation = link.evaluate("""a => {
          a.click();
          const target = document.querySelector(a.hash);
          return [target.getBoundingClientRect().top, a.getAttribute('aria-current'),
                  getComputedStyle(target.querySelector('h3')).animationDuration];
        }""")
        self.assertEqual(current, "location")
        self.assertAlmostEqual(y, page.locator(".toolbar").bounding_box()["height"] + 6, delta=1)
        self.assertEqual(animation, "0.9s")
        expect(page.locator("#season-2017-01")).to_be_focused()
        page.emulate_media(reduced_motion="reduce")
        page.locator('.nav-link[href="#category-ova-tv"]').click()
        expect(page.locator("#category-ova-tv h3")).to_have_css("animation-name", "none")
        expect(page.locator('.nav-link[href="#category-ova-tv"]')).to_have_attribute("aria-current", "location")
        page.locator("#category-stage").evaluate("g => g.scrollIntoView()")
        expect(page.locator('.nav-link[href="#category-stage"]')).to_have_attribute("aria-current", "location")

    def test_short_screen_sidebar_follows_current_without_moving_page(self):
        page = self.open_page(1366, 768)
        sidebar = page.locator("#sidebar")
        stage = sidebar.locator('a[href="#category-stage"]')
        self.assertTrue(stage.evaluate("a => a.getBoundingClientRect().bottom > a.closest('aside').clientHeight"))
        y = page.evaluate("""() => {
          window.scrollTo(0, document.documentElement.scrollHeight);
          return window.scrollY;
        }""")
        expect(stage).to_have_attribute("aria-current", "location")
        expect(stage).to_be_in_viewport(ratio=1)
        expect(page.locator("#category-stage h3")).to_be_in_viewport()
        self.assertGreater(sidebar.evaluate("el => el.scrollTop"), 0)
        self.assertEqual(page.evaluate("window.scrollY"), y)
        self.assert_no_horizontal_overflow(page, 1366)

    def test_text_selection_uses_the_theme_highlight(self):
        for color, expected in (("light", "rgb(250, 230, 163)"), ("dark", "rgb(98, 74, 31)")):
            with self.subTest(color=color):
                page = self.open_page(color_scheme=color)
                selected = page.evaluate("""() => {
                  const title = document.querySelector('.entry .title-text');
                  const range = document.createRange();
                  range.selectNodeContents(title);
                  const selection = getSelection();
                  selection.removeAllRanges();
                  selection.addRange(range);
                  return getComputedStyle(title, '::selection').backgroundColor;
                }""")
                self.assertEqual(selected, expected)
                page.close()

    def test_toolbar_keeps_only_its_bottom_rule(self):
        page = self.open_page()
        toolbar = page.locator(".toolbar")
        expect(toolbar).to_have_css("border-top-width", "0px")
        expect(toolbar).to_have_css("border-bottom-width", "1px")
        expect(toolbar).to_have_css("border-bottom-color", "rgb(208, 196, 179)")

    def test_back_to_top_visibility_and_focus(self):
        page = self.open_page(motion="no-preference")
        button = page.locator(".back-top")
        toolbar = page.locator(".toolbar")
        stuck = re.compile(r"\bstuck\b")
        expect(button).to_be_hidden()
        expect(toolbar).not_to_have_class(stuck)
        page.evaluate("window.scrollTo(0, 479)")
        expect(toolbar).to_have_class(stuck)
        expect(button).to_be_hidden()
        page.evaluate("window.scrollTo(0, 480)")
        expect(button).to_be_visible()
        expect(button).to_have_accessible_name("回到顶部")
        expect(button.locator(".back-top-label")).to_be_hidden()
        bounds = button.bounding_box()
        self.assertAlmostEqual(bounds["width"], bounds["height"], delta=1)
        self.choose(page, "lang", "zh-Hant")
        expect(button).to_have_accessible_name("回到頂部")
        button.press("Enter")
        expect(page.locator("#catalog")).to_be_focused()
        self.assertEqual(page.evaluate("window.scrollY"), 0)
        expect(button).to_be_hidden()
        expect(toolbar).not_to_have_class(stuck)

    def test_sticky_toolbar_accepts_fractional_top_at_high_dpi(self):
        page = self.open_page(device_scale_factor=1.25)
        toolbar = page.locator(".toolbar")
        stuck = re.compile(r"\bstuck\b")
        self.assertEqual(page.evaluate("window.scrollY"), 0)
        expect(toolbar).not_to_have_class(stuck)

        # Device scale emulation alone doesn't guarantee a fractional sticky position.
        toolbar.evaluate("el => el.style.top = '0.5px'")
        page.evaluate("window.scrollTo(0, 479)")
        self.assertGreater(page.evaluate("window.scrollY"), 0)
        top = toolbar.evaluate("el => el.getBoundingClientRect().top")
        self.assertGreater(top, 0)
        self.assertLess(top, 1)
        expect(toolbar).to_have_class(stuck)

    def test_external_links_have_plain_labels(self):
        page = self.open_page()
        expect(page.locator(".quick-links a:visible")).to_have_text(
            ["字幕存储库", "问题反馈", "反馈表单"], use_inner_text=True)
        self.assertFalse(page.locator("body").evaluate("body => body.textContent.includes('↗')"),
                         "The catalog contains an external-link arrow")
        self.assertTrue(page.locator('a[href^="http"]').evaluate_all("""links => links.every(a =>
            a.target === '_blank' && a.relList.contains('noopener') && a.relList.contains('noreferrer'))"""))

    def test_icons_render_as_masked_svg(self):
        page = self.open_page(storage={"density": "single"})
        page.evaluate("window.scrollTo(0, 480)")

        def styles(selector, pseudo, *properties):
            return page.locator(selector).first.evaluate(
                """(el, [pseudo, properties]) => {
                    const computed = getComputedStyle(el, pseudo);
                    return properties.map(property => computed[property]);
                }""", [pseudo, list(properties)])

        def assert_masked(selector, pseudo, size=None):
            mask_image, width, height = styles(selector, pseudo, "maskImage", "width", "height")
            self.assertTrue(mask_image.startswith('url("data:image/svg+xml,'), f"{selector} has no SVG mask: {mask_image}")
            if size:
                self.assertEqual((width, height), (size, size), selector)

        # The glyphs are gone from the markup; titles may still contain a multiplication sign.
        for selector in (".chevron", ".caret", ".close-drawer", ".guide-close"):
            expect(page.locator(selector).first).to_have_text("")
        assert_masked(".entry .expand-toggle:visible .chevron", None, "10px")
        page.locator('[data-option="group"][value="done"]').click()
        assert_masked(".active-filters .chip", "::after", "10px")
        page.locator(".toolbar [data-reset]").click()
        assert_masked("[data-show-status] .caret", None, "9px")
        assert_masked(".back-top", "::before", "16px")
        page.set_viewport_size({"width": 375, "height": 812})
        page.locator(".open-drawer").click()
        assert_masked(".close-drawer", "::before", "16px")
        page.keyboard.press("Escape")
        page.locator("footer [data-guide-open]:visible").click()
        assert_masked(".guide-close", "::before", "16px")

    def test_japanese_alias_font_stack(self):
        page = self.open_page()
        font_family = page.locator(".alias[lang=ja]").first.evaluate("el => getComputedStyle(el).fontFamily")
        self.assertEqual([font.strip(" '\"") for font in font_family.split(",")], [
            "Hiragino Kaku Gothic ProN", "BIZ UDPGothic", "Meiryo", "Yu Gothic Medium", "Yu Gothic",
            "Noto Sans CJK JP", "sans-serif",
        ])

    def test_type_scale_uses_eight_steps(self):
        allowed = {11, 12, 13, 14, 15, 17, 20, 28}
        for width, height in ((1440, 900), (375, 812)):
            with self.subTest(width=width):
                page = self.open_page(width, height)
                sizes = page.evaluate("""() => {
                  const sizes = new Set();
                  for (const el of document.querySelectorAll('body *')) {
                    const hasText = [...el.childNodes].some(node => node.nodeType === Node.TEXT_NODE && node.textContent.trim());
                    if (hasText && !el.closest('.sr-only') && el.getClientRects().length) {
                      sizes.add(parseFloat(getComputedStyle(el).fontSize));
                    }
                  }
                  return [...sizes].sort((a, b) => a - b);
                }""")
                self.assertLessEqual(set(sizes), allowed, sizes)
                page.close()

    def test_status_pills_use_neutral_chips_with_four_tones(self):
        themes = {
            "light": {"ink": "rgb(36, 29, 23)", "border": "rgb(229, 221, 209)",
                      "dots": {"done": "rgb(47, 100, 48)", "ongoing": "rgb(146, 84, 12)",
                               "plan": "rgb(99, 81, 123)", "dead": "rgb(99, 87, 81)"}},
            "dark": {"ink": "rgb(244, 237, 230)", "border": "rgb(49, 41, 35)",
                     "dots": {"done": "rgb(166, 218, 153)", "ongoing": "rgb(243, 198, 119)",
                              "plan": "rgb(205, 182, 229)", "dead": "rgb(199, 184, 176)"}},
        }
        for color, theme in themes.items():
            with self.subTest(color=color):
                page = self.open_page(color_scheme=color)
                pills = page.locator(".entry .state").evaluate_all("""states => states.map(state => ({
                    tone: state.dataset.tone,
                    group: state.closest('.entry').dataset.statusGroup,
                    color: getComputedStyle(state).color,
                    background: getComputedStyle(state).backgroundColor,
                    border: getComputedStyle(state).borderTopColor,
                    dot: getComputedStyle(state, '::before').backgroundColor,
                }))""")
                self.assertEqual(len(pills), len(self.records))
                self.assertEqual({pill["tone"] for pill in pills}, set(theme["dots"]))
                for pill in pills:
                    self.assertEqual(pill["tone"], pill["group"])
                    self.assertEqual(pill["color"], theme["ink"])
                    self.assertEqual(pill["background"], "rgba(0, 0, 0, 0)")
                    self.assertEqual(pill["border"], theme["border"])
                    self.assertEqual(pill["dot"], theme["dots"][pill["tone"]])
                page.close()

    def test_desktop_catalog_columns(self):
        page = self.open_page()
        group = page.locator("#season-2023-10")
        labels = group.locator(".group-heading .col-label")
        expect(labels).to_have_text(["集数", "标签", "状态", "字幕"], use_inner_text=True)
        row = group.locator(MULTI_TAG_ROW)
        expect(row.locator(".episodes")).to_have_text("13 集")
        expect(row.locator(".tags > span")).to_have_text(["中日双语", "合作 · Airota"], use_inner_text=True)
        expect(row.locator(".no-subtitle")).to_have_attribute("aria-hidden", "true")
        for selector in (".episodes .empty-cell", ".tags .empty-cell"):
            placeholder = page.locator(selector).first
            expect(placeholder).to_have_text("—")
            expect(placeholder).to_have_attribute("aria-hidden", "true")

        # Measure the label text rather than the grid item, which can stretch across the column.
        centers = labels.evaluate_all("""labels => labels.map(label => {
          const range = document.createRange();
          range.selectNodeContents(label);
          const { left, width } = range.getBoundingClientRect();
          return left + width / 2;
        })""")
        heading = group.locator(".group-heading h3").bounding_box()
        self.assertAlmostEqual(row.locator(".title").bounding_box()["x"], heading["x"], delta=1)
        for center, cell in zip(centers, [
            row.locator(".episodes"), row.locator(".tags"), row.locator(".state"), row.locator(".no-subtitle"),
        ], strict=True):
            bounds = cell.bounding_box()
            self.assertAlmostEqual(bounds["x"] + bounds["width"] / 2, center, delta=1)
        link = group.locator(".subtitle").first.bounding_box()
        self.assertAlmostEqual(link["x"] + link["width"] / 2, centers[-1], delta=1)

        bilingual, collaborator = [tag.bounding_box() for tag in row.locator(".tags > span").all()]
        self.assertAlmostEqual(bilingual["y"], collaborator["y"], delta=1)
        self.assertAlmostEqual(bilingual["height"], collaborator["height"], delta=1)
        # Tags, status and the subtitle button share one pill size.
        for selector in (".tags > span", ".state", ".subtitle"):
            expect(group.locator(selector).first).to_have_css("font-size", "12px")
        heights = [bilingual["height"], row.locator(".state").bounding_box()["height"], link["height"]]
        self.assertEqual(len({round(height, 1) for height in heights}), 1, heights)
        self.choose(page, "lang", "zh-Hant")
        expect(labels).to_have_text(["集數", "標籤", "狀態", "字幕"], use_inner_text=True)

    def test_desktop_centered_shell_and_responsive_widths(self):
        for width, height in ((1440, 900), (1920, 1080), (2560, 1440)):
            with self.subTest(width=width):
                page = self.open_page(width, height)
                entries = page.locator(".entries").first.bounding_box()
                self.assertAlmostEqual(entries["width"], 1010, delta=20)
                self.assert_no_horizontal_overflow(page, width)

                root = page.locator("html")
                shell = page.locator(".shell")
                sidebar = page.locator(".sidebar")
                main = page.locator("main").bounding_box()
                frame = shell.bounding_box()
                side = sidebar.bounding_box()
                right_gutter = root.evaluate("el => el.offsetWidth") - frame["x"] - frame["width"]
                self.assertLessEqual(frame["width"], 1376)
                self.assertAlmostEqual(frame["x"], right_gutter, delta=2)
                self.assertEqual(side["width"], 280)
                self.assertGreater(side["x"], 0)
                self.assertAlmostEqual(side["x"] + side["width"], main["x"], delta=1)

                brand_y = sidebar.locator(".sidebar-brand").bounding_box()["y"]
                self.assertAlmostEqual(brand_y, page.locator(".masthead").bounding_box()["y"], delta=1)
                search = sidebar.locator("[data-search]")
                search_box = search.bounding_box()
                toolbar = page.locator(".toolbar").bounding_box()
                self.assertAlmostEqual(search_box["y"] + search_box["height"] / 2,
                                       toolbar["y"] + toolbar["height"] / 2, delta=1)

                if width == 1440:
                    self.assertTrue(sidebar.evaluate("""el => el.scrollHeight <= el.clientHeight &&
                                                               el.scrollWidth <= el.clientWidth"""))
                    self.assert_october_link_fits(sidebar)
                    first_filter = sidebar.locator('[data-option="group"]').first
                    for name, control in (("search", search), ("first filter", first_filter)):
                        with self.subTest(control=name):
                            self.assert_focus_ring_fits(control, "#sidebar")
                if width == 1920:
                    expect(root).to_have_css("scrollbar-gutter", "stable")
                    self.assertGreater(root.evaluate("el => el.scrollHeight"), height)
                    search.fill("Slow Start")
                    expect(page.locator(".toolbar [data-result-count]")).to_have_text("1")
                    self.assertLessEqual(root.evaluate("el => el.scrollHeight"), height)
                    self.assertAlmostEqual(shell.bounding_box()["x"], frame["x"], delta=1)
                page.close()

        with self.subTest(width=1024):
            page = self.open_page(1024, 768)
            self.assertGreaterEqual(page.locator(".entry .names").first.bounding_box()["width"], 220)
            self.assert_no_horizontal_overflow(page, 1024)
            page.close()

    def test_mobile_catalog_metadata(self):
        for width, height in ((375, 812), (320, 740)):
            with self.subTest(width=width):
                page = self.open_page(width, height)
                row = page.locator(MULTI_TAG_ROW)
                expect(row.locator(".episodes")).to_be_visible()
                expect(row.locator(".tags")).to_be_visible()
                expect(page.locator(".meta .empty-cell:visible")).to_have_count(0)
                expect(page.locator(".meta:visible:not(:has(.ep-value, .fact-extra, .fact-collab))")).to_have_count(0)
                overlaps = page.locator(".entry").evaluate_all("""rows => rows.filter(row => {
                  const episodes = row.querySelector('.episodes').getBoundingClientRect();
                  const tags = row.querySelector('.tags').getBoundingClientRect();
                  return episodes.width && tags.width && episodes.right > tags.left + 1 &&
                    tags.right > episodes.left + 1 && episodes.bottom > tags.top + 1 && tags.bottom > episodes.top + 1;
                }).map(row => row.dataset.titleHans)""")
                self.assertEqual(overlaps, [])
                self.assert_no_horizontal_overflow(page, width)
                page.close()

    def test_tablet_cards_below_desktop_breakpoint(self):
        page = self.open_page(768, 1024)
        row = page.locator(MULTI_TAG_ROW)
        self.assertGreater(row.locator(".episodes").bounding_box()["y"], row.locator(".state").bounding_box()["y"])
        label = page.locator(".group-heading .col-label").first
        expect(label).to_be_hidden()
        expect(row.locator(".no-subtitle")).to_be_visible()
        expect(row.locator(".no-subtitle")).to_have_text("—")
        page.evaluate("document.fonts.ready.then(() => true)")
        # The card gives the title the whole row minus the status chip, unlike the five-column table.
        title_column = row.evaluate("el => parseFloat(getComputedStyle(el).gridTemplateColumns)")
        self.assertGreaterEqual(title_column, 400)

        def clipped_titles():
            return page.locator(".title-text").evaluate_all("""titles => titles.filter(title => {
              const rect = title.getBoundingClientRect();
              return rect.height && rect.top >= 0 && rect.top < innerHeight && title.scrollWidth > title.clientWidth;
            }).map(title => title.closest('.entry').dataset.titleHans)""")

        longest = max((entry["title"] for _, entry in self.records), key=len)
        title_text = page.locator(f'.entry[data-title-hans="{longest}"] .title-text')
        toggle = page.locator(f'.entry[data-title-hans="{longest}"] .expand-toggle')
        # Multi-line cards wrap a long title instead of truncating it.
        title_text.scroll_into_view_if_needed()
        self.assertFalse(title_text.evaluate("el => el.scrollWidth > el.clientWidth"))
        self.assertGreaterEqual(title_text.bounding_box()["height"], 40)
        self.assertEqual(clipped_titles(), [])
        self.assert_no_horizontal_overflow(page, 768)
        # Single-line cards keep truncating, and a truncated title stays expandable to its full text.
        self.choose(page, "density", "single")
        self.assertTrue(title_text.evaluate("el => el.scrollWidth > el.clientWidth"))
        expect(toggle).to_be_visible()
        toggle.click()
        expect(toggle).to_have_attribute("aria-expanded", "true")
        self.assertFalse(title_text.evaluate("el => el.scrollWidth > el.clientWidth"))
        self.choose(page, "density", "multi")
        page.set_viewport_size({"width": 959, "height": 1024})
        expect(label).to_be_hidden()
        self.assertEqual(clipped_titles(), [])
        page.set_viewport_size({"width": 960, "height": 1024})
        expect(label).to_be_visible()
        expect(page.locator(".open-drawer")).to_be_hidden()
        self.assert_no_horizontal_overflow(page, 960)

    def test_mobile_metadata_wraps_with_long_collaborator(self):
        page = self.open_page(width=320, height=740)
        row = page.locator(MULTI_TAG_ROW)
        row.locator(".fact-collab").evaluate("el => el.textContent += 'LongCollaboratorName'.repeat(8)")
        episodes = row.locator(".episodes").bounding_box()
        tags = row.locator(".tags").bounding_box()
        self.assertLessEqual(episodes["y"] + episodes["height"], tags["y"])
        self.assert_no_horizontal_overflow(page, 320)

    def assert_october_link_fits(self, sidebar):
        october = sidebar.locator('a[href="#season-2020-10"]')
        expect(october.locator("small")).to_have_text("24")
        self.assertTrue(october.evaluate("""a => {
            const cell = a.getBoundingClientRect();
            const month = a.querySelector('span').getBoundingClientRect();
            const count = a.querySelector('small').getBoundingClientRect();
            return month.x >= cell.x && month.right < count.x && count.right <= cell.right &&
                   count.top < month.bottom && count.bottom > month.top;
        }"""))

    def test_mobile_and_tablet_drawer(self):
        for width, height in ((375, 812), (320, 740), (768, 1024)):
            with self.subTest(width=width):
                page = self.open_page(width, height, motion="no-preference" if width == 375 else "reduce")
                expect(page.locator(".mobile-head")).to_have_css("position", "sticky")
                expect(page.locator(".toolbar")).not_to_have_css("position", "sticky")
                expect(page.locator(".quick-links a:visible")).to_have_count(3)
                sidebar, opener = page.locator("#sidebar"), page.locator(".open-drawer")
                self.assert_no_horizontal_overflow(page, width)
                if width == 375:
                    for button in page.locator('.mobile-head [data-option="lang"]').all():
                        bounds = button.bounding_box()
                        self.assertGreaterEqual(min(bounds["width"], bounds["height"]), 28)
                expect(sidebar).to_be_hidden()
                opener.click()
                expect(sidebar).to_have_attribute("aria-modal", "true")
                expect(page.locator(".close-drawer")).to_be_focused()
                self.assert_october_link_fits(sidebar)
                page.keyboard.press("Shift+Tab")
                expect(sidebar.locator("a").last).to_be_focused()
                page.keyboard.press("Tab")
                expect(page.locator(".close-drawer")).to_be_focused()
                self.choose(page, "sub", "yes")
                page.keyboard.press("Escape")
                expect(opener).to_be_focused()
                expect(opener.locator("[data-active-count]")).to_have_text("1")
                self.choose(page, "lang", "zh-Hant")
                self.assert_results(page, lambda e: e.get("subtitle_url"))
                opener.click()
                sidebar.locator('a[href="#category-movie"]').click()
                expect(sidebar).to_be_hidden()
                expect(page.locator("#category-movie")).to_be_focused()
                expect(page.locator("#category-movie")).to_be_in_viewport()
                self.assert_no_horizontal_overflow(page, width)
                page.close()

    def test_mobile_drawer_shows_live_count_and_resets_filters_midpage(self):
        page = self.open_page(375, 812, query="?sub=yes")
        page.evaluate("window.scrollTo(0, 1000)")
        expect(page.locator(".toolbar")).not_to_be_in_viewport()
        page.locator(".open-drawer").click()
        summary = page.locator(".drawer-summary")
        count = summary.locator("[data-result-count]")
        reset = summary.get_by_role("button", name="清除筛选")
        expect(summary).to_be_visible()
        expect(count).to_have_text(str(sum(bool(entry.get("subtitle_url")) for _, entry in self.records)))
        self.choose(page, "language", "bilingual")
        expected = sum(bool(entry.get("subtitle_url") and entry.get("extra") == "JPCH") for _, entry in self.records)
        expect(count).to_have_text(str(expected))
        expect(page.locator(".toolbar [data-result-count]")).to_have_text(str(expected))
        expect(page.locator(".toolbar [data-reset]")).to_be_visible()
        reset.click()
        expect(count).to_have_text(str(len(self.records)))
        self.assert_results(page, lambda e: True)
        expect(page.locator("[data-reset]:visible")).to_have_count(0)
        expect(page.locator(".sidebar")).to_have_attribute("aria-modal", "true")
        expect(page.locator('.sidebar [data-option="group"][value="all"]')).to_be_focused()
        self.assertEqual(urlsplit(page.url).query, "")
        self.assert_no_horizontal_overflow(page, 375)

    def test_no_javascript_catalog_and_anchors(self):
        for width, height in ((1440, 900), (375, 812), (320, 740)):
            with self.subTest(width=width):
                page = self.open_page(width, height, javascript=False, color_scheme="dark")
                expect(page.locator("html")).to_have_css("background-color", "rgb(20, 17, 15)")
                expect(page.locator(".entry:visible")).to_have_count(len(self.records))
                expect(page.locator(".filter-panel")).to_be_hidden()
                expect(page.locator("#catalog-guide")).to_be_hidden()
                expect(page.locator(".back-top")).to_be_hidden()
                link = page.locator("footer [data-guide-open]:visible")
                expect(link).to_have_attribute("href", re.compile(r"^https://github\.com/.*#注意事项$"))
                expect(link).not_to_have_attribute("aria-haspopup", "dialog")
                expect(page.locator(".nav-link:visible")).to_have_count(len({group for group, _ in self.records}))
                page.locator('a[href="#category-live-action"]').click()
                expect(page.locator("#category-live-action h3")).to_be_in_viewport()
                self.assert_no_horizontal_overflow(page, width)
                if width == 375 and (output := os.environ.get("CATALOG_SCREENSHOTS")):
                    page.screenshot(path=Path(output) / "375x812-dark-no-js.png")
                page.close()
        fallback = self.open_page(query="?lang=zh-Hant", deferred=False)
        expect(fallback.locator("footer [data-guide-open]:visible")).to_have_attribute(
            "href", re.compile(r"README_ZH-HANT\.md#注意事項$"))

    def test_guide_opens_from_footer_and_restores_focus(self):
        page = self.open_page(query="?lang=zh-Hans&q=Slow+Start")
        opener = page.locator("footer [data-guide-open]:visible")
        expect(page.locator("[data-guide-open]:visible")).to_have_count(1)
        expect(page.locator("footer")).to_contain_text("本组字幕基于 CC BY-NC-ND 4.0 协议授权", use_inner_text=True)
        dialog = page.get_by_role("dialog")
        expect(dialog).to_be_hidden()
        opener.click()
        close = dialog.get_by_role("button", name="关闭", exact=True)
        expect(dialog).to_have_accessible_name("注意事项")
        expect(close).to_be_focused()
        expect(dialog.get_by_role("heading", name="字幕存储说明")).to_be_visible()
        expect(dialog.locator(".guide-preferences")).to_have_count(0)
        expect(dialog.locator("tbody tr")).to_have_count(9)
        note = dialog.get_by_role("row", name=re.compile(r"^Web ver\. Done"))
        expect(note).to_contain_text("也可能是 TV 合集", use_inner_text=True)
        packs = dialog.get_by_role("link", name="打包下载")
        expect(packs).to_have_attribute("href", re.compile(r"/releases/tag/subtitle_pkg$"))
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        expect(opener).to_be_focused()
        expect(page.locator("[data-search]:visible")).to_have_value("Slow Start")
        self.choose(page, "lang", "zh-Hant")
        self.choose(page, "theme", "dark")
        opener.click()
        expect(dialog).to_have_accessible_name("注意事項")
        expect(dialog.get_by_role("heading", name="字幕儲存說明")).to_be_visible()
        expect(dialog.get_by_role("link", name="查看原文")).to_have_attribute("href", re.compile(r"README_ZH-HANT\.md#注意事項$"))
        expect(dialog).to_have_css("background-color", "rgb(28, 24, 21)")
        dialog.get_by_role("button", name="關閉", exact=True).click()
        expect(dialog).to_be_hidden()
        expect(opener).to_be_focused()

    def test_guide_backdrop_closes_and_restores_focus(self):
        page = self.open_page()
        opener = page.locator("footer [data-guide-open]:visible")
        dialog = page.get_by_role("dialog")
        opener.click()
        # Click the side border, where the event targets the dialog itself.
        bounds = dialog.bounding_box()
        page.mouse.click(bounds["x"] + 0.5, bounds["y"] + bounds["height"] / 2)
        expect(dialog).to_be_visible()
        dialog.evaluate("el => el.click()")
        expect(dialog).to_be_visible()

        page.mouse.click(0, 0)
        expect(dialog).to_be_hidden()
        expect(opener).to_be_focused()

    def test_layouts_in_both_languages_and_color_schemes(self):
        output = os.environ.get("CATALOG_SCREENSHOTS")
        if output:
            output = Path(output)
            output.mkdir(parents=True, exist_ok=True)
        for width, height, locale, color in (
            (1440, 900, "zh-CN", "light"), (1440, 900, "zh-CN", "dark"),
            (1440, 900, "zh-TW", "light"), (1440, 900, "zh-TW", "dark"),
            (1920, 1080, "zh-CN", "light"), (1920, 1080, "zh-CN", "dark"),
            (1366, 768, "zh-CN", "light"), (1366, 768, "zh-CN", "dark"),
            (768, 1024, "zh-CN", "light"), (768, 1024, "zh-TW", "dark"),
            (375, 812, "zh-CN", "light"), (375, 812, "zh-CN", "dark"), (320, 740, "zh-TW", "dark"),
        ):
            with self.subTest(width=width, locale=locale, color=color):
                page = self.open_page(width, height, locale=locale, color_scheme=color)
                root = page.locator("html")
                expect(root).to_have_attribute("lang", "zh-Hant" if locale == "zh-TW" else "zh-Hans")
                expect(root).to_have_css("background-color", "rgb(20, 17, 15)" if color == "dark" else "rgb(246, 242, 236)")
                self.assert_no_horizontal_overflow(page, width)
                if output:
                    filename = f"{width}x{height}-{locale}-{color}"
                    page.screenshot(path=output / f"{filename}.png")
                    if width >= 1440 and locale == "zh-CN":
                        page.locator('.nav-link[href="#season-2026-04"]').click()
                        page.screenshot(path=output / f"{filename}-scrolled.png")
                    if (width, locale, color) == (1440, "zh-CN", "light"):
                        page.evaluate("window.scrollTo(0, 0)")
                        self.choose(page, "density", "single")
                        page.screenshot(path=output / "1440x900-single.png")
                        page.locator("footer").scroll_into_view_if_needed()
                        page.screenshot(path=output / "1440x900-footer.png")
                    if width == 1366:
                        page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
                        expect(page.locator('.nav-link[href="#category-stage"]')).to_have_attribute("aria-current", "location")
                        page.screenshot(path=output / f"{filename}-bottom.png")
                    if width == 375:
                        page.evaluate("window.scrollTo(0, 1000)")
                        page.locator(".open-drawer").click()
                        self.choose(page, "sub", "yes")
                        page.screenshot(path=output / f"{filename}-drawer.png")
                    if width == 320:
                        page.locator(".open-drawer").click()
                        page.screenshot(path=output / "320x740-drawer.png")
                        page.keyboard.press("Escape")
                        page.locator("footer [data-guide-open]:visible").click()
                        page.screenshot(path=output / "320x740-guide.png")
                page.close()


if __name__ == "__main__":
    unittest.main()
