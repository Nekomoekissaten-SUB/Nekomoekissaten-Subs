export const meta = {
  name: "pre-push-catalog",
  title: "Check catalog before push",
  description: "Runs the catalog data checks from GitHub Actions against the local working tree.",
  whenToUse: "Before pushing changes to the subtitle catalog.",
  params: {
    dotnet: {
      type: "string",
      description: "Path to the dotnet executable for SDK 10.0.300 or later. Defaults to dotnet on PATH.",
      default: "",
    },
    build_pages: {
      type: "boolean",
      description: "Also build the site with the GitHub Pages settings. Requires Lunet on PATH and does not deploy anything.",
      default: false,
    },
  },
  steps: [
    { id: "sdk", title: "Check the .NET SDK" },
    { id: "sync-titles", title: "Generate Traditional Chinese titles", after: ["sdk"] },
    { id: "check-data", title: "Validate the catalog", after: ["sync-titles"] },
    { id: "test", title: "Run unit tests", after: ["check-data"] },
    { id: "build-pages", title: "Build GitHub Pages (optional)", after: ["test"] },
  ],
};

const { root, dotnet, version } = await step("sdk", async () => {
  const repo = await tools.shell_command({ command: "git rev-parse --show-toplevel", timeoutMs: 5000 });
  if (repo.exitCode !== 0) throw new Error(`Run from the catalog repository.\n${repo.stderr.trim()}`);
  const root = repo.stdout.trim();
  const windows = /^(?:[A-Za-z]:|[/\\]{2})/.test(root);
  const invoke = windows
    ? (path) => `& '${path.replace(/['‘’]/g, "$&$&")}'`
    : (path) => `'${path.replaceAll("'", "'\\''")}'`;
  const dotnet = args.dotnet ? invoke(args.dotnet) : "dotnet";
  const result = await tools.shell_command({ command: `${dotnet} --version`, workdir: root, timeoutMs: 10000 });
  const version = result.stdout.trim();
  const match = /^(\d+)\.(\d+)\.(\d+)(?:[-+].+)?$/.exec(version);
  if (result.exitCode !== 0 || !match || Number(match[1]) < 10
      || (Number(match[1]) === 10 && Number(match[2]) === 0 && Number(match[3]) < 300)) {
    throw new Error([
      "The catalog requires .NET SDK 10.0.300 or later.",
      "Put dotnet on PATH or select an existing executable with the dotnet parameter.",
      version,
      result.stderr.trim(),
    ].filter(Boolean).join("\n"));
  }
  return { root, dotnet, version };
});

function runCheck(id, command) {
  return step(id, async () => {
    const result = await tools.shell_command({ command, workdir: root, timeoutMs: 120000 });
    const output = [result.stdout.trim(), result.stderr.trim()].filter(Boolean).join("\n");
    if (result.exitCode !== 0) throw new Error(`${id} failed (exit ${result.exitCode}).\n${output}`);
    return output;
  });
}

const sync = await runCheck("sync-titles", `${dotnet} run --file tools/sync_hant_titles.cs`);
const check = await runCheck("check-data", `${dotnet} run --file tools/check_data.cs`);
const tests = await runCheck("test", `${dotnet} run --file tests/catalog_tests.cs`);
if (args.build_pages) {
  await runCheck("build-pages", "cd site && lunet -d ghpages=1 build");
}

return [
  `Catalog checks passed with .NET SDK ${version}.`,
  "",
  "```text",
  sync,
  check,
  tests,
  "```",
  "",
  args.build_pages ? "The local GitHub Pages build passed." : "The Pages build was skipped. Enable `build_pages` to run it locally.",
].join("\n");
