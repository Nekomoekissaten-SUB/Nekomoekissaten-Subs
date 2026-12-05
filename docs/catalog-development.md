# Subtitle catalog

Lunet renders the catalog, both Chinese interface languages and all project rows into a single static page. The browser loads local CSS and JavaScript. The first visit uses the browser's Chinese language preference unless a saved choice or a `?lang=zh-Hans` / `?lang=zh-Hant` URL override takes precedence. With JavaScript disabled, readers can still browse the complete list and follow the catalog, subtitle, and GitHub guide links.

The demo is a snapshot of all 604 rows in the public GitHub Projects Anime view on 2026-12-04. The unfiltered view reported 604 items, and the conversion matched all 604, including the full film group. It is not an export of archived or otherwise non-visible items. There is no ongoing sync.

## Edit the data

- `site/.lunet/data/seasons/YYYY-MM.toml` is one file per TV season. The month is `01`, `04`, `07`, or `10`.
- `site/.lunet/data/categories/` contains one file per non-season category. **TV anime** includes `tv-old`. **Anime films and OVA** includes `movie`, `ova-tv`, and `ova-original`. **Other** includes `live-action` and `stage`, and reserves `uncategorized` for future entries.
- Each entry begins with `[[project]]`. To update an entry, find its title in the season file and edit the corresponding block. To add an entry, copy a block and edit its values.
- Each entry requires `title` and `status`. Japanese and English titles, episode count, subtitle URL, bilingual marker and collaborator are optional. Omit optional keys when unknown. The subtitle URL and production status are independent.
- Add `title_zh_hant` within an entry to set its exact Traditional Chinese title. For example, `title_zh_hant = "乾物妹！小埋 OAD2 Ep.14"` supplies the correct spelling for this OAD. The sync script uses OpenCCSharp for `s2tw` conversion, applying Taiwan character variants without replacing regional vocabulary. It preserves titles containing Japanese kana. A middle dot alone also occurs in Chinese titles and allows conversion.
- `site/.lunet/data/ui.toml` defines Simplified Chinese labels, status groups and tones, and the order of navigation families and categories. `ui_hant.toml` mirrors its keys with Traditional Chinese labels. Keep the in-page guide, status labels, and notes aligned with the two repository READMEs. When adding a category, register its label and include its key in exactly one navigation family in both vocabularies.

## Verify and build

Use .NET SDK 10.0.300 or later and the Lunet .NET tool (`dotnet tool install --global lunet`). From the repository root, run the following commands. The file-based apps restore their pinned NuGet packages on first use.

```sh
dotnet run --file tools/sync_hant_titles.cs
dotnet run --file tools/check_data.cs
dotnet run --file tests/catalog_tests.cs
cd site
lunet build
```

GitHub Actions and the CodeAlta `pre-push-catalog` workflow run the same three .NET apps. In CodeAlta, enable `build_pages` to reproduce the Pages build locally without publishing.

The generator replaces `site/.lunet/data/titles_zh_hant.toml`, which contains translated titles and comparison keys produced by NFKC normalization followed by `ToLowerInvariant()`. Lunet uses these keys to drop redundant Japanese and English display lines without changing the source titles. Run it after editing titles. A direct `lunet build` without the generated file falls back to original titles and a case-insensitive comparison without Unicode normalization. Each row uses its explicit Traditional title first, then a generated translation, then its original title.

The validator checks catalog fields, URL syntax, both vocabularies, the guide structure, status metadata and category assignments before the build.

The browser checks are manual and separate from both workflows. To run them against the generated page, install `playwright==1.58.0` in a Python environment, run `python -m playwright install chromium`, then run `python tests/browser_catalog.py` from the repository root. Set `CATALOG_SCREENSHOTS` to an output directory to save screenshots of the tested layouts.

Open `site/.lunet/build/www/index.html` in a browser or serve its output directory. Local builds use a placeholder URL.

## Publish to GitHub Pages

Set **Settings → Pages → Build and deployment → Source** to **GitHub Actions**. The [Catalog checks and Pages workflow](../.github/workflows/catalog.yml) publishes the Lunet output after checks pass on a push to `master` that changes the catalog or its workflow. You can also run the workflow manually on `master`. Pull requests still build and run checks without publishing.

Run `lunet -d ghpages=1 build` from `site/` to reproduce the Pages build. `config.scriban` sets the Pages origin and repository path in this mode. The single-page sitemap uses that address, and Lunet generates `robots.txt` with a link to the sitemap. The workflow publishes both files with the rest of `site/.lunet/build/www`.
