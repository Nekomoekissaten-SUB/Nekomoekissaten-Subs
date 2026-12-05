using System.Text.RegularExpressions;
using Tomlyn.Model;

static class CatalogValidator
{
    private static readonly HashSet<string> TextFields = ["title", "title_zh_hant", "title_ja", "title_en", "collaborator"];
    private static readonly HashSet<string> ProjectFields = [.. TextFields, "status", "episodes", "subtitle_url", "extra"];
    private static readonly HashSet<string> StatusGroups = ["done", "ongoing", "plan", "dead"];
    private static readonly HashSet<string> StatusTones = ["bd", "done", "update", "sync", "ongoing", "plan", "dead"];
    private static readonly string[] GuideText = ["license_heading", "storage_heading", "status_heading", "status_code",
        "status_note", "unpackaged", "feedback", "storage_intro", "package_types", "naming"];
    private static readonly HashSet<string> GuideLists = ["notices", "license_terms", "package_name", "package_exceptions"];
    private static readonly string[] Links = ["storage", "packages", "issues", "form", "license", "readme", "downgit", "effects", "japanese"];

    public static int Run(string data, TextWriter output, TextWriter error)
    {
        List<string> errors = [];
        TomlTable statuses, extras, categories;
        try
        {
            var baseline = ReadVocabulary(data, "ui.toml", errors);
            var mirror = ReadVocabulary(data, "ui_hant.toml", errors);
            CompareLocales(baseline, mirror, [], errors);
            categories = RequireTable(baseline, "categories");
            ValidateNavigation(baseline, categories, errors);
            statuses = RequireTable(baseline, "status");
            extras = RequireTable(baseline, "extras");
        }
        catch (Exception ex) when (CatalogFiles.IsReadError(ex) || ex is InvalidDataException)
        {
            error.WriteLine($"Invalid catalog vocabulary: {ex.Message}");
            return 1;
        }

        int records = 0, groups = 0;
        foreach (var directory in CatalogFiles.Groups)
        foreach (var path in Directory.EnumerateFileSystemEntries(Path.Combine(data, directory)).Order(StringComparer.Ordinal))
        {
            var name = $"{directory}/{Path.GetFileName(path)}";
            var stem = Path.GetFileNameWithoutExtension(path);
            var validGroup = directory == "seasons" ? Regex.IsMatch(stem, @"\A[0-9]{4}-(01|04|07|10)\z") : categories.ContainsKey(stem);
            if (!File.Exists(path) || Path.GetExtension(path) != ".toml" || !validGroup)
            {
                errors.Add($"{name}: invalid group filename");
                continue;
            }

            TomlTable document;
            try
            {
                document = CatalogFiles.ReadTable(path);
            }
            catch (Exception ex) when (CatalogFiles.IsReadError(ex))
            {
                errors.Add($"{name}: {ex.Message}");
                continue;
            }

            var rows = CatalogFiles.ArrayItems(CatalogFiles.Get(document, "project"))?.ToArray();
            if (document.Count != 1 || rows is not { Length: > 0 })
            {
                errors.Add($"{name}: expected one or more [[project]] entries");
                continue;
            }

            groups++;
            for (var index = 0; index < rows.Length; index++)
            {
                var where = $"{name} / project #{index + 1}";
                if (rows[index] is not TomlTable entry)
                {
                    errors.Add($"{where}: expected a table");
                    continue;
                }

                records++;
                ValidateProject(entry, statuses, extras, where, errors);
            }
        }

        if (records == 0)
            errors.Add("No project records found");
        if (errors.Count > 0)
        {
            foreach (var message in errors)
                error.WriteLine(message);
            return 1;
        }
        output.WriteLine($"Validated {records} project records in {groups} groups");
        return 0;
    }

    private static void ValidateProject(TomlTable entry, TomlTable statuses, TomlTable extras, string where, List<string> errors)
    {
        string[] required = ["title", "status"];
        foreach (var key in entry.Keys.Where(key => !ProjectFields.Contains(key))
            .Concat(required.Where(key => !entry.ContainsKey(key))).Order(StringComparer.Ordinal))
            errors.Add($"{where} / {key}: missing or unsupported field");
        foreach (var key in entry.Keys.Where(TextFields.Contains).Order(StringComparer.Ordinal))
            if (!NonBlank(entry[key]))
                errors.Add($"{where} / {key}: expected nonblank text");
        foreach (var (key, allowed) in new[] { ("status", statuses), ("extra", extras) })
            if (entry.TryGetValue(key, out var value) && (value is not string text || !allowed.ContainsKey(text)))
                errors.Add($"{where} / {key}: unknown value {value}");
        if (entry.TryGetValue("episodes", out var episodes) && episodes is not (long and >= 0L))
            errors.Add($"{where} / episodes: expected a nonnegative integer");
        if (entry.TryGetValue("subtitle_url", out var link) && !ValidLink(link))
            errors.Add($"{where} / subtitle_url: expected an HTTP(S) URL");
    }

    private static TomlTable ReadVocabulary(string data, string name, List<string> errors)
    {
        var ui = CatalogFiles.ReadTable(Path.Combine(data, name));
        ValidateGuide(ui, name, errors);
        foreach (var (key, status) in RequireTable(ui, "status"))
        foreach (var (field, allowed) in new[] { ("group", StatusGroups), ("tone", StatusTones) })
        {
            var value = status is TomlTable table ? CatalogFiles.Get(table, field) : null;
            if (value is not string text || !allowed.Contains(text))
                errors.Add($"{name} / status.{key}.{field}: unknown value {value ?? "(missing)"}");
        }
        return ui;
    }

    private static void ValidateGuide(TomlTable ui, string name, List<string> errors)
    {
        void RequireText(TomlTable table, string key, string where)
        {
            if (!NonBlank(CatalogFiles.Get(table, key)))
                errors.Add($"{name} / {where}: expected nonblank localized text");
        }

        RequireText(ui, "guide_title", "guide_title");
        RequireText(ui, "copyright", "copyright");
        if (CatalogFiles.Get(ui, "guide") is TomlTable guide)
        {
            foreach (var key in GuideText)
                RequireText(guide, key, $"guide.{key}");
            foreach (var key in GuideLists)
            {
                var items = CatalogFiles.ArrayItems(CatalogFiles.Get(guide, key))?.ToArray();
                if (items is not { Length: > 0 } || !items.All(NonBlank))
                    errors.Add($"{name} / guide.{key}: expected nonblank localized list items");
            }
        }
        else
            errors.Add($"{name} / guide: expected a table");

        if (CatalogFiles.Get(ui, "links") is TomlTable links)
        {
            foreach (var key in Links)
            {
                if (CatalogFiles.Get(links, key) is not TomlTable link)
                {
                    errors.Add($"{name} / links.{key}: expected a link table");
                    continue;
                }
                RequireText(link, "label", $"links.{key}.label");
                if (!ValidLink(CatalogFiles.Get(link, "url")))
                    errors.Add($"{name} / links.{key}.url: expected an HTTP(S) URL");
            }
        }
        else
            errors.Add($"{name} / links: expected a table");
    }

    private static void CompareLocales(TomlTable baseline, TomlTable mirror, string[] prefix, List<string> errors)
    {
        foreach (var key in baseline.Keys.Union(mirror.Keys).Order(StringComparer.Ordinal))
        {
            string[] path = [.. prefix, key];
            var where = string.Join('.', path);
            if (!baseline.TryGetValue(key, out var a) || !mirror.TryGetValue(key, out var b))
            {
                errors.Add($"{where}: key missing from {(baseline.ContainsKey(key) ? "ui_hant.toml" : "ui.toml")}");
                continue;
            }

            var items = CatalogFiles.ArrayItems(a);
            var otherItems = CatalogFiles.ArrayItems(b);
            if (a?.GetType() != b?.GetType() && (items is null || otherItems is null))
                errors.Add($"{where}: locale types differ");
            else if (a is TomlTable left && b is TomlTable right)
                CompareLocales(left, right, path, errors);
            else if (path is ["links", "readme", "url"])
                continue; // The localized READMEs have different URLs, which are validated separately.
            else if (items is not null && otherItems is not null && prefix is ["guide"] && GuideLists.Contains(key))
            {
                if (items.Count() != otherItems.Count())
                    errors.Add($"{where}: locale list lengths differ");
            }
            else if (items is not null || (prefix is ["status", ..] && key is "tone" or "group") || key == "url")
            {
                if (!MetadataEquals(a, b))
                    errors.Add($"{where}: locale metadata differs");
            }
            else if (!NonBlank(a) || !NonBlank(b))
                errors.Add($"{where}: expected nonblank localized text");
        }
    }

    private static bool MetadataEquals(object? a, object? b)
    {
        if (a is TomlTable left && b is TomlTable right)
            return left.Count == right.Count && left.All(pair => right.TryGetValue(pair.Key, out var other) && MetadataEquals(pair.Value, other));
        if (CatalogFiles.ArrayItems(a) is { } items && CatalogFiles.ArrayItems(b) is { } otherItems)
            return items.Count() == otherItems.Count() && items.Zip(otherItems, MetadataEquals).All(equal => equal);
        return Equals(a, b);
    }

    private static void ValidateNavigation(TomlTable ui, TomlTable categories, List<string> errors)
    {
        var navigation = RequireTable(ui, "navigation");
        var order = CatalogFiles.ArrayItems(CatalogFiles.Get(ui, "navigation_order"))?.ToArray();
        if (order is null || order.Length != navigation.Count || order.Distinct().Count() != navigation.Count
            || !order.All(item => item is string key && navigation.ContainsKey(key)))
            errors.Add("navigation_order: expected each navigation family exactly once");

        Dictionary<string, int> assignments = new(StringComparer.Ordinal);
        foreach (var (family, value) in navigation)
        {
            var items = value is TomlTable table ? CatalogFiles.ArrayItems(CatalogFiles.Get(table, "categories")) : null;
            if (items is null || items.Any(item => item is not string))
            {
                errors.Add($"navigation.{family}.categories: expected a list of category names");
                continue;
            }
            foreach (var category in items.Cast<string>())
                assignments[category] = assignments.GetValueOrDefault(category) + 1;
        }
        foreach (var category in assignments.Keys.Union(categories.Keys).Order(StringComparer.Ordinal))
            if (!categories.ContainsKey(category) || assignments.GetValueOrDefault(category) != 1)
                errors.Add($"navigation: expected {category} exactly once in both categories and navigation");
    }

    private static TomlTable RequireTable(TomlTable table, string key) =>
        CatalogFiles.Get(table, key) as TomlTable ?? throw new InvalidDataException($"{key}: expected a table");

    private static bool NonBlank(object? value) => value is string text && !string.IsNullOrWhiteSpace(text);

    private static bool ValidLink(object? value)
    {
        if (value is not string link || link.Any(c => char.IsWhiteSpace(c) || c < ' ' || c is '\\' or '<' or '>' or '"')
            || !Uri.TryCreate(link, UriKind.Absolute, out var uri) || uri.Scheme is not ("http" or "https")
            || uri.Host.Length == 0 || uri.Port == 0)
            return false;
        var hostStart = link.IndexOf("://", StringComparison.Ordinal);
        if (hostStart < 0)
            return false;
        var authority = link.AsSpan(hostStart + 3);
        var end = authority.IndexOfAny('/', '?', '#');
        return !(end < 0 ? authority : authority[..end]).Contains('@');
    }
}
