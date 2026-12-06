#!/usr/bin/env dotnet
#:include ../tools/CatalogFiles.cs
#:include ../tools/CatalogValidator.cs
#:include ../tools/CatalogTitles.cs
#:package xunit.v3@3.2.2

using Tomlyn.Model;
using Xunit;

public sealed class CatalogValidationTests : IDisposable
{
    private readonly CatalogFixture fixture = new();
    private readonly string labels;

    public CatalogValidationTests()
    {
        var source = File.ReadAllText(Path.Combine(CatalogFiles.DataDirectory(), "ui.toml")).ReplaceLineEndings("\n");
        labels = """
            navigation_order = ["tv"]
            guide_title = "Notes"
            copyright = "License"
            [navigation.tv]
            categories = ["movie"]
            [categories]
            movie = "Films"
            [status]
            Done = { label = "Done", group = "done", tone = "done" }
            [extras]
            """ + "\n" + source[source.IndexOf("[links]", StringComparison.Ordinal)..];
        WriteLabels(labels, labels);
    }

    [Fact]
    public void AcceptsAndCountsDuplicateTitlesWithoutIds()
    {
        fixture.Write("seasons/2026-01.toml", """
            [[project]]
            title = "Same title"
            status = "Done"
            [[project]]
            title = "Same title"
            status = "Done"
            title_zh_hant = "別名"
            subtitle_url = "https://example.org/subtitles/@project"
            episodes = 0
            """);

        var (exit, output, errors) = Validate();
        Assert.Equal(0, exit);
        Assert.Empty(errors);
        Assert.Equal("Validated 2 project records in 1 groups", output.Trim());
    }

    [Fact]
    public void RejectsMissingTitleUnknownStatusAndInvalidUrl()
    {
        fixture.Write("seasons/2026-01.toml", """
            [[project]]
            status = "Unknown"
            subtitle_url = "not a URL"
            """);

        AssertErrors("title: missing or unsupported field", "status: unknown value", "subtitle_url: expected an HTTP(S) URL");
    }

    [Fact]
    public void RejectsBlankTraditionalTitle()
    {
        fixture.Write("seasons/2026-04.toml", """
            [[project]]
            title = "A"
            status = "Done"
            title_zh_hant = " "
            """);

        AssertErrors("title_zh_hant: expected nonblank text");
    }

    [Theory]
    [InlineData("https:///no-authority")]
    [InlineData("https://example.org:0/")]
    [InlineData("https://example.org:65536/")]
    [InlineData("https://user@example.org/")]
    [InlineData("https://@example.org/")]
    public void RejectsMissingHostsInvalidPortsAndUserInfo(string url)
    {
        fixture.Write("seasons/2026-01.toml", $"""
            [[project]]
            title = "A"
            status = "Done"
            subtitle_url = "{url}"
            """);

        AssertErrors("subtitle_url: expected an HTTP(S) URL");
    }

    [Fact]
    public void ChecksNestedMirrorKeysInBothDirections()
    {
        WriteLabels(labels, labels.Replace("label = \"Done\"", "name = \"完成\""));
        AssertErrors("status.Done.label: key missing from ui_hant.toml", "status.Done.name: key missing from ui.toml");
    }

    [Fact]
    public void RejectsInvalidAndDivergentStatusMetadata()
    {
        WriteLabels(labels.Replace("group = \"done\"", "group = \"typo\""), labels.Replace("tone = \"done\"", "tone = \"unknown\""));
        AssertErrors("ui.toml / status.Done.group: unknown value", "ui_hant.toml / status.Done.tone: unknown value");

        WriteLabels(labels, labels.Replace("tone = \"done\"", "tone = \"plan\""));
        AssertErrors("status.Done.tone: locale metadata differs");
    }

    [Theory]
    [InlineData("[]")]
    [InlineData("[\"movie\", \"movie\"]")]
    public void RejectsCategoriesMissingFromNavigationOrListedTwice(string categories)
    {
        var invalid = labels.Replace("categories = [\"movie\"]", "categories = " + categories);
        WriteLabels(invalid, invalid);
        AssertErrors("navigation: expected movie exactly once");
    }

    [Fact]
    public void AcceptsTranslatedGuideListsAndReadmeUrls()
    {
        WriteProject();
        WriteLabels(labels, labels.Replace("#注意事项", "/blob/master/README_ZH-HANT.md#注意事項")
            .Replace("合作作品会标注合作字幕组，感谢各合作组。", "合作作品會標註合作字幕組，感謝各合作組。"));

        var (exit, _, errors) = Validate();
        Assert.Equal(0, exit);
        Assert.Empty(errors);
    }

    [Fact]
    public void RejectsGuideContentMissingFromBothLocalesAndBadLinks()
    {
        var invalid = labels.Replace("license_heading = \"字幕授权\"\n", "")
            .Replace("url = \"https://downgit.github.io/\"", "url = \"not a URL\"");
        WriteLabels(invalid, invalid);
        AssertErrors("guide.license_heading: expected nonblank localized text", "links.downgit.url: expected an HTTP(S) URL");
    }

    [Fact]
    public void RejectsGuideListsWithBlankItemsOrMismatchedLength()
    {
        var invalid = labels.Replace("  \"合作作品会标注合作字幕组，感谢各合作组。\",\n", "")
            .Replace("  \"本组字幕一般为简繁中文字幕，中日双语字幕会另行标注。\",", "  \" \",");
        WriteLabels(labels, invalid);
        AssertErrors("guide.notices: expected nonblank localized list items", "guide.notices: locale list lengths differ");
    }

    [Fact]
    public void RejectsEmptyCatalog() => AssertErrors("No project records found");

    private void WriteProject() => fixture.Write("seasons/2026-01.toml", "[[project]]\ntitle = \"A\"\nstatus = \"Done\"\n");

    private void WriteLabels(string baseline, string mirror)
    {
        fixture.Write("ui.toml", baseline);
        fixture.Write("ui_hant.toml", mirror);
    }

    private (int Exit, string Output, string Errors) Validate()
    {
        using StringWriter output = new(), error = new();
        var exit = CatalogValidator.Run(fixture.Data, output, error);
        return (exit, output.ToString(), error.ToString());
    }

    private void AssertErrors(params string[] expected)
    {
        var (exit, _, errors) = Validate();
        Assert.Equal(1, exit);
        foreach (var message in expected)
            Assert.Contains(message, errors);
    }

    public void Dispose() => fixture.Dispose();
}

public sealed class TraditionalTitleTests : IDisposable
{
    private const string TitleMap = "titles_zh_hant.toml";
    private readonly CatalogFixture fixture = new();

    [Fact]
    public async Task ConvertsBothGroupsPreservingKanaOverridesAndUnicodeComparisonKeys()
    {
        fixture.Write("seasons/2026-10.toml", """
            [[project]]
            title = '台风 "后篇"'
            [[project]]
            title = "续・终物语"
            [[project]]
            title = "少女の战场"
            [[project]]
            title = "ｶﾅ战场"
            [[project]]
            title = "干物妹"
            title_zh_hant = "乾物妹"
            title_ja = "ＡＢＣ ｶﾅ"
            title_en = "ABC カナ"
            [[project]]
            title = "Straße"
            title_en = "STRASSE"
            title_ja = "İΣς𐐀 😀"
            """);
        fixture.Write("categories/movie.toml", """
            [[project]]
            title = "带着电脑"
            [[project]]
            title = '台风 "后篇"'
            [[project]]
            title = "夜里奔驰"
            """);
        fixture.Write(TitleMap, "obsolete = 'old'");

        var first = await GenerateAsync();
        var map = CatalogFiles.ReadTable(Path.Combine(fixture.Data, TitleMap));
        var translations = Assert.IsType<TomlTable>(map["translations"]);
        Assert.Equal(4, translations.Count);
        Assert.Equal("颱風 \"後篇\"", translations["台风 \"后篇\""]);
        Assert.Equal("帶著電腦", translations["带着电脑"]);
        Assert.Equal("續・終物語", translations["续・终物语"]);
        Assert.Equal("夜裡奔馳", translations["夜里奔驰"]);
        Assert.False(map.ContainsKey("obsolete"));
        var forms = Assert.IsType<TomlTable>(map["normalized"]);
        Assert.Equal("abc カナ", forms["ＡＢＣ ｶﾅ"]);
        Assert.Equal("abc カナ", forms["ABC カナ"]);
        Assert.Equal("straße", forms["Straße"]);
        Assert.Equal("strasse", forms["STRASSE"]);
        Assert.Equal("乾物妹", forms["乾物妹"]);
        Assert.Equal("İσς𐐨 😀", forms["İΣς𐐀 😀"]);
        Assert.Equal(first, await GenerateAsync());
    }

    [Fact]
    public async Task KeepsExistingOutputIfGenerationFails()
    {
        fixture.Write("seasons/2026-01.toml", "[[project]]\ntitle = '台风'\n");
        fixture.Write("categories/movie.toml", "[[project]]\nstatus = 'Done'\n");
        fixture.Write(TitleMap, "old = true\n");

        using StringWriter error = new();
        Assert.Equal(1, await CatalogTitles.RunAsync(fixture.Data, TextWriter.Null, error));
        Assert.Contains("missing title", error.ToString());
        Assert.Equal("old = true\n", File.ReadAllText(Path.Combine(fixture.Data, TitleMap)));
        Assert.Empty(Directory.EnumerateFiles(fixture.Data, "*.tmp"));
    }

    private async Task<string> GenerateAsync()
    {
        using StringWriter error = new();
        var exit = await CatalogTitles.RunAsync(fixture.Data, TextWriter.Null, error);
        Assert.True(exit == 0, error.ToString());
        return File.ReadAllText(Path.Combine(fixture.Data, TitleMap));
    }

    public void Dispose() => fixture.Dispose();
}

sealed class CatalogFixture : IDisposable
{
    public string Data { get; } = Directory.CreateTempSubdirectory("catalog-test-").FullName;

    public CatalogFixture()
    {
        foreach (var group in CatalogFiles.Groups)
            Directory.CreateDirectory(Path.Combine(Data, group));
    }

    public void Write(string path, string content) => File.WriteAllText(Path.Combine(Data, path), content);

    public void Dispose() => Directory.Delete(Data, recursive: true);
}
