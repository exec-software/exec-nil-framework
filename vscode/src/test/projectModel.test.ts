import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import * as path from "node:path";
import * as fs from "node:fs";
import * as os from "node:os";
import test from "node:test";
import { findProjectFile, parseProject, parseProjectJson, projectInvocation, projectNeedsInterpreter, readProject } from "../projectModel";
import { resolveNyTool } from "../toolchain";

const root = path.resolve("project-tests");
const file = path.join(root, "nil.project.json");
const manifest = { schema: "nil.project.v1", name: "hello", entry: "src/main.matrix" };

test("project defaults resolve relative to its manifest independently of process cwd", () => {
  assert.deepEqual(parseProject(JSON.stringify(manifest), file), {
    projectFile: file, directory: root, name: "hello", edition: "original", entry: path.join(root, "src/main.matrix"),
    includePaths: [root], outputDirectory: path.join(root, "build"), analysis: { disabledRules: [], warningsAsErrors: false }, projectReferences: []
  });
  const project = parseProject(JSON.stringify({ ...manifest, includePaths: ["lib", "lib", "."], sdkPath: "../sdk",
    outputDirectory: "artifacts", analysis: { disabledRules: ["NIL1001", "NIL2002"], warningsAsErrors: true } }), file);
  assert.deepEqual(project.includePaths, [root, path.join(root, "lib")]);
  assert.equal(project.sdkPath, path.resolve(root, "../sdk"));
  assert.equal(project.outputDirectory, path.join(root, "artifacts"));
  assert.equal(project.analysis.warningsAsErrors, true);
});

test("project editions preserve the original default and accept the declared 2026 semantics in each format", () => {
  assert.equal(parseProject(JSON.stringify(manifest), file).edition, "original");
  for (const edition of ["original", "2026"] as const) {
    const variants: readonly (readonly [string, string])[] = [
      [JSON.stringify({ ...manifest, edition }), "json"],
      [`schema: nil.project.v1\nname: hello\nentry: src/main.matrix\nedition: "${edition}"\n`, "yaml"],
      [`nildata 1\nobject\n schema is "nil.project.v1"\n name is "hello"\n entry is "src/main.matrix"\n edition is "${edition}"\nend object\n`, "nildata"]
    ];
    for (const [text, format] of variants) {
      assert.equal(parseProject(text, path.join(root, `nil.project.${format}`)).edition, edition);
    }
  }
  for (const edition of ["", "2027", "ORIGINAL", 2026, true, null, [], {}]) {
    assert.throws(() => parseProject(JSON.stringify({ ...manifest, edition }), file), /edition/);
  }
  assert.throws(() => parseProject("schema: nil.project.v1\nname: hello\nentry: src/main.matrix\nedition: 2026\n",
    path.join(root, "nil.project.yaml")), /edition/);
  const schema = JSON.parse(fs.readFileSync(path.resolve("schemas/nil.project.schema.json"), "utf8"));
  assert.equal(schema.properties.edition.type, "string");
  assert.deepEqual(schema.properties.edition.enum, ["original", "2026"]);
  assert.equal(schema.properties.edition.default, "original");
});

test("project parsing rejects ambiguous JSON, unsupported fields and wrong policy types", () => {
  for (const text of ['{"schema":"nil.project.v1","schema":"nil.project.v1"}',
    '{"schema":"nil.project.v1","schem\\u0061":"nil.project.v1"}', '{"a":[1,]}', '{"a":true,}',
    '{"a":01}', '{"a":NaN}', '{"a":"\\uZZZZ"}', '{"a":"unterminated}', 'null trailing']) {
    assert.throws(() => parseProjectJson(text));
  }
  for (const extra of [{ schema: "nil.project.v2" }, { typo: true }, { name: "../outside" }, { name: "source.matrix" },
    { name: "x".repeat(129) }, { entry: "not-a-source.txt" }, { entry: "bad\0.matrix" }, { includePaths: [7] },
    { sdkPath: "" }, { outputDirectory: null }, { analysis: { ignoredRules: [] } },
    { analysis: { warningsAsErrors: "true" } }, { analysis: { disabledRules: ["NIL1001", "NIL1001"] } },
    { analysis: { disabledRules: ["unknown"] } }]) {
    assert.throws(() => parseProject(JSON.stringify({ ...manifest, ...extra }), file), JSON.stringify(extra));
  }
  for (const text of ['{"entry":"\\ud800.ny"}', '{"\\udfff":"value"}']) assert.throws(() => parseProjectJson(text));
  assert.deepEqual(parseProjectJson('"\\ud83d\\ude00"'), "😀");
  assert.throws(() => parseProjectJson(" ".repeat(1024 * 1024 + 1)), /1 MiB/);
  assert.throws(() => parseProjectJson("[".repeat(34) + "0" + "]".repeat(34)), /nesting/);
});

test("project discovery selects the nearest ancestor and stays within the workspace", () => {
  const nested = path.join(root, "apps", "demo", "nil.project.json");
  const source = path.join(root, "apps", "demo", "src", "main.ny");
  const available = new Set([file, nested, path.resolve(root, "../nil.project.json")]);
  assert.equal(findProjectFile(source, root, candidate => available.has(candidate)), nested);
  available.delete(nested);
  assert.equal(findProjectFile(source, root, candidate => available.has(candidate)), file);
  available.delete(file);
  assert.equal(findProjectFile(source, root, candidate => available.has(candidate)), undefined);
  assert.equal(findProjectFile(path.resolve(root, "../outside.ny"), root, () => true), undefined);
});

test("project invocation passes filenames and program arguments literally", () => {
  const invocation = projectInvocation({ builder: "/sdk tools/nilbuild", compiler: "/sdk tools/nilcompiler",
    interpreter: "/sdk tools/nilinterpreter", projectFile: "/workspace/a;$(no)/nil.project.json",
    sdkPath: "/sdk tools", action: "run", target: "native", programArgs: ["two words", "$(no)", "--flag"] });
  assert.deepEqual(invocation, { command: "/sdk tools/nilbuild", args: ["run", "--project",
    "/workspace/a;$(no)/nil.project.json", "--target", "native", "--sdk", "/sdk tools",
    "--compiler", "/sdk tools/nilcompiler", "--interpreter", "/sdk tools/nilinterpreter", "--", "two words", "$(no)", "--flag"] });
  assert.equal(projectInvocation({ builder: "nilbuild", compiler: "nilcompiler", projectFile: file,
    action: "check", target: "vm", programArgs: ["ignored"] }).args.includes("--"), false);
});

test("nilbuild resolves from canonical copied SDK layout", () => {
  // Each simulated host must use its own path grammar, not the test runner's.
  for (const platform of ["linux", "win32"] as const) {
    const api = platform === "win32" ? path.win32 : path.posix;
    const sdk = api.join(platform === "win32" ? "C:\\project-tests" : "/project-tests", "sdk");
    const executable = api.join(sdk, "nilbuild" + (platform === "win32" ? ".exe" : ""));
    assert.equal(resolveNyTool({ tool: "nilbuild", sdkPath: sdk, platform,
      environment: {}, isExecutable: candidate => candidate === executable }).executable, executable);
  }
});

test("project builds use bundled interpretation unless loose NIL is explicitly requested", () => {
  const common = { builder: "nilbuild", compiler: "nilcompiler", interpreter: "custom interpreter",
    projectFile: file, target: "vm" as const };
  for (const action of ["build", "run"] as const) {
    const bundled = projectInvocation({ ...common, action });
    assert.equal(bundled.args.includes("--no-bundle"), false);
    assert.equal(bundled.args[bundled.args.indexOf("--interpreter") + 1], "custom interpreter");
    const loose = projectInvocation({ ...common, action, noBundle: true, programArgs: ["--literal"] });
    assert.equal(loose.args.filter(arg => arg === "--no-bundle").length, 1);
    if (action === "run") assert.deepEqual(loose.args.slice(-2), ["--", "--literal"]);
  }
  assert.throws(() => projectInvocation({ ...common, action: "check", noBundle: true }), /Loose NIL/);
  assert.throws(() => projectInvocation({ ...common, action: "build", target: "native", noBundle: true }), /Loose NIL/);
});

test("project tool discovery accounts for the embedded interpreter at build time", () => {
  assert.equal(projectNeedsInterpreter("build", "vm"), true);
  assert.equal(projectNeedsInterpreter("run", "vm"), true);
  assert.equal(projectNeedsInterpreter("build", "vm", true), false);
  assert.equal(projectNeedsInterpreter("run", "vm", true), true);
  assert.equal(projectNeedsInterpreter("check", "vm"), false);
  for (const action of ["check", "build", "run"] as const) {
    assert.equal(projectNeedsInterpreter(action, "native"), false);
  }
});


test("project files reject malformed UTF-8 and BOM consistently with the driver", () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "nil-project-model-"));
  const projectFile = path.join(directory, "nil.project.json");
  try {
    fs.writeFileSync(projectFile, Buffer.from([0xff, 0xfe]));
    assert.throws(() => readProject(projectFile));
    fs.writeFileSync(projectFile, "\uFEFF" + JSON.stringify(manifest));
    assert.throws(() => readProject(projectFile));
    fs.writeFileSync(projectFile, JSON.stringify(manifest));
    assert.equal(readProject(projectFile).name, "hello");
  } finally { fs.rmSync(directory, { recursive: true, force: true }); }
});


test("project files reject FIFOs without blocking the editor", { skip: process.platform === "win32" }, () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "nil-project-fifo-"));
  const projectFile = path.join(directory, "nil.project.json");
  try {
    execFileSync("mkfifo", [projectFile]);
    const script = `try { require(process.argv[1]).readProject(process.argv[2]); process.exitCode = 1; }
      catch (error) { if (!/regular file/.test(error.message)) throw error; }`;
    execFileSync(process.execPath, ["-e", script, path.resolve("out-test/projectModel.js"), projectFile], { timeout: 2000 });
  } finally { fs.rmSync(directory, { recursive: true, force: true }); }
});
