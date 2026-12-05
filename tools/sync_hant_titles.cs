#!/usr/bin/env dotnet
#:include CatalogFiles.cs
#:include CatalogTitles.cs

Console.OutputEncoding = System.Text.Encoding.UTF8;
return await CatalogTitles.RunAsync(CatalogFiles.DataDirectory(), Console.Out, Console.Error);
