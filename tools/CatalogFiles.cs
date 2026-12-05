#:package Tomlyn@2.10.1
#:property PublishAot=false

using System.Runtime.CompilerServices;
using System.Text;
using Tomlyn;
using Tomlyn.Model;

static class CatalogFiles
{
    public static readonly string[] Groups = ["seasons", "categories"];
    private static readonly UTF8Encoding Utf8 = new(encoderShouldEmitUTF8Identifier: false, throwOnInvalidBytes: true);

    public static string DataDirectory([CallerFilePath] string source = "") =>
        Path.GetFullPath(Path.Combine(Path.GetDirectoryName(source)!, "..", "site", ".lunet", "data"));

    public static TomlTable ReadTable(string path) =>
        TomlSerializer.Deserialize<TomlTable>(File.ReadAllText(path, Utf8))!;

    public static object? Get(TomlTable table, string key) => table.TryGetValue(key, out var value) ? value : null;

    public static IEnumerable<object?>? ArrayItems(object? value) => value switch
    {
        TomlArray items => items,
        TomlTableArray tables => tables,
        _ => null,
    };

    public static bool IsReadError(Exception error) =>
        error is IOException or UnauthorizedAccessException or TomlException or DecoderFallbackException;
}
