#:package CXuesong.OpenCCSharp.Presets@0.0.1-int.6

using System.Text;
using System.Text.RegularExpressions;
using OpenCCSharp.Conversion;
using OpenCCSharp.Presets;
using Tomlyn;
using Tomlyn.Model;
using TriesSharp.Collections;

static class CatalogTitles
{
    private static readonly Regex Kana = new(@"[\u3041-\u309f\u30a1-\u30fa\u30fc-\u30ff\u31f0-\u31ff\uff66-\uff9f]");

    public static async Task<int> RunAsync(string data, TextWriter output, TextWriter error)
    {
        try
        {
            var converter = await CreateConverterAsync();
            Generate(data, output, converter);
            return 0;
        }
        catch (Exception ex) when (CatalogFiles.IsReadError(ex) || ex is InvalidDataException)
        {
            error.WriteLine($"Could not generate Traditional Chinese titles: {ex.Message}");
            return 1;
        }
    }

    private static async Task<ScriptConverterBase> CreateConverterAsync()
    {
        // s2tw applies Taiwan character variants without the TW preset's regional vocabulary replacements.
        var standard = await ChineseConversionPresets.GetConverterAsync(ChineseConversionVariant.Hans, ChineseConversionVariant.Hant);
        var presets = typeof(ChineseConversionPresets);
        using var dictionary = presets.Assembly.GetManifestResourceStream(presets, "ConversionDictionaries.TWVariants.tris")
            ?? throw new InvalidDataException("OpenCCSharp is missing its Taiwan variant dictionary.");
        var variants = new TrieStringPrefixDictionary(await TrieSerializer.Deserialize(dictionary));
        return new ChainedScriptConverter([standard, new ScriptConverter(new LongestPrefixLexer(variants), variants)]);
    }

    private static void Generate(string data, TextWriter output, ScriptConverterBase converter)
    {
        SortedDictionary<string, string> translations = new(StringComparer.Ordinal);
        SortedDictionary<string, string> normalized = new(StringComparer.Ordinal);
        int records = 0, kana = 0, overrides = 0;

        foreach (var directory in CatalogFiles.Groups)
        foreach (var path in Directory.EnumerateFiles(Path.Combine(data, directory), "*.toml").Order(StringComparer.Ordinal))
        {
            var rows = CatalogFiles.ArrayItems(CatalogFiles.Get(CatalogFiles.ReadTable(path), "project"))
                ?? throw new InvalidDataException($"{path}: expected [[project]] entries");
            foreach (var row in rows)
            {
                if (row is not TomlTable entry)
                    throw new InvalidDataException($"{path}: expected a project table");
                records++;
                var title = ReadTitle(entry, "title", path) ?? throw new InvalidDataException($"{path}: missing title");
                string traditional;
                if (ReadTitle(entry, "title_zh_hant", path) is { } exactTitle)
                {
                    traditional = exactTitle;
                    overrides++;
                }
                else if (Kana.IsMatch(title))
                {
                    traditional = title;
                    kana++;
                }
                else
                {
                    traditional = converter.Convert(title);
                    if (traditional != title)
                        translations[title] = traditional;
                }

                foreach (var value in new[] { title, traditional, ReadTitle(entry, "title_ja", path), ReadTitle(entry, "title_en", path) })
                    if (value is not null && !normalized.ContainsKey(value))
                        normalized.Add(value, value.Normalize(NormalizationForm.FormKC).ToLowerInvariant());
            }
        }

        TomlTable tables = new()
        {
            ["translations"] = MakeTable(translations),
            ["normalized"] = MakeTable(normalized),
        };
        var content = TomlSerializer.Serialize(tables, new TomlSerializerOptions { NewLine = TomlNewLineKind.Lf });
        // Replace only after the complete map is written, including on concurrent builds.
        var temporary = Path.Combine(data, $".titles-{Guid.NewGuid():N}.tmp");
        try
        {
            File.WriteAllText(temporary, content);
            File.Move(temporary, Path.Combine(data, "titles_zh_hant.toml"), overwrite: true);
        }
        finally
        {
            File.Delete(temporary);
        }
        output.WriteLine($"Scanned {records} records: wrote {translations.Count} titles, skipped {kana} kana titles and {overrides} overrides");
    }

    private static string? ReadTitle(TomlTable entry, string key, string path) =>
        entry.TryGetValue(key, out var value)
            ? value as string ?? throw new InvalidDataException($"{path}: {key} must be text")
            : null;

    private static TomlTable MakeTable(SortedDictionary<string, string> entries)
    {
        TomlTable table = new();
        foreach (var (key, value) in entries)
            table.Add(key, value);
        return table;
    }
}
