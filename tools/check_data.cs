#!/usr/bin/env dotnet
#:include CatalogFiles.cs
#:include CatalogValidator.cs

Console.OutputEncoding = System.Text.Encoding.UTF8;
return CatalogValidator.Run(CatalogFiles.DataDirectory(), Console.Out, Console.Error);
