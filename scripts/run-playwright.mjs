#!/usr/bin/env node
/**
 * Runs the Playwright journeys. Playwright is a development dependency of frontend/, so
 * `pnpm install` puts the locked version in frontend/node_modules, and that is the one used:
 *
 *   1. PLAYWRIGHT_CLI (explicit override)
 *   2. frontend/node_modules/playwright (the normal case)
 *   3. otherwise the newest stable copy found in frontend/node_modules/@playwright/test, the
 *      global npm root or the npm/npx cache (_npx), linked into frontend/node_modules
 *
 * The chosen package directory is also exported as NODE_PATH so tests can `import` from
 * "playwright/test". Chromium is installed on demand if no browser build is present.
 */
import { execFileSync, spawn } from "node:child_process";
import { existsSync, readdirSync, readFileSync, realpathSync, rmSync, symlinkSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(scriptDir, "..");
const frontendDir = path.join(repoRoot, "frontend");

function versionOf(cliPath) {
  try {
    const packageFile = path.join(path.dirname(cliPath), "package.json");
    return JSON.parse(readFileSync(packageFile, "utf8")).version ?? "0.0.0";
  } catch {
    return "0.0.0";
  }
}

function compareVersions(a, b) {
  const left = a.split(".").map(Number);
  const right = b.split(".").map(Number);
  for (let index = 0; index < Math.max(left.length, right.length); index += 1) {
    const diff = (left[index] ?? 0) - (right[index] ?? 0);
    if (diff !== 0) return diff;
  }
  return 0;
}

/** Installations elsewhere on the machine, for a checkout whose dependencies are not installed. */
function collectFallbacks() {
  const candidates = [];
  const push = (cliPath) => {
    if (cliPath && existsSync(cliPath)) candidates.push(path.resolve(cliPath));
  };

  push(path.join(frontendDir, "node_modules", "@playwright", "test", "cli.js"));

  try {
    const npmRoot = execFileSync(
      process.platform === "win32" ? "npm.cmd" : "npm",
      ["root", "-g"],
      { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] },
    ).trim();
    push(path.join(npmRoot, "playwright", "cli.js"));
    push(path.join(npmRoot, "@playwright", "test", "cli.js"));
  } catch {
    // npm is optional; ignore.
  }

  const npxCaches =
    process.platform === "win32"
      ? [path.join(process.env.LOCALAPPDATA ?? "", "npm-cache", "_npx")]
      : [path.join(os.homedir(), ".npm", "_npx")];
  for (const cache of npxCaches) {
    if (!existsSync(cache)) continue;
    for (const entry of readdirSync(cache)) {
      push(path.join(cache, entry, "node_modules", "playwright", "cli.js"));
      push(path.join(cache, entry, "node_modules", "@playwright", "test", "cli.js"));
    }
  }

  return [...new Set(candidates)];
}

/** Prefer stable releases; never pick a nightly/alpha over an installed stable copy. */
function rankCandidates(candidates) {
  return candidates
    .map((cliPath) => {
      const version = versionOf(cliPath);
      return { cliPath, version, prerelease: version.includes("-") };
    })
    .sort((left, right) => {
      if (left.prerelease !== right.prerelease) return left.prerelease ? 1 : -1;
      return compareVersions(right.version, left.version);
    });
}

/**
 * Node's ESM resolver ignores NODE_PATH, and this package is `"type": "module"`, so the
 * Playwright test runner needs a real node_modules entry for `import ... from "playwright/test"`.
 * A junction to the discovered package reuses the local install without downloading anything.
 */
function ensureModuleLink(packageDir) {
  const linkPath = path.join(frontendDir, "node_modules", "playwright");
  try {
    if (existsSync(linkPath)) {
      const resolved = realpathSync(linkPath);
      if (resolved === realpathSync(packageDir)) return;
      return; // A real installation already wins; nothing to do.
    }
    if (!existsSync(path.dirname(linkPath))) return;
    symlinkSync(packageDir, linkPath, process.platform === "win32" ? "junction" : "dir");
    console.error(`[playwright] linked ${packageDir} -> ${linkPath}`);
  } catch (error) {
    console.error(`[playwright] could not link local install: ${error.message}`);
  }
}


function hasChromium() {
  const root =
    process.env.PLAYWRIGHT_BROWSERS_PATH ??
    (process.platform === "win32"
      ? path.join(process.env.LOCALAPPDATA ?? "", "ms-playwright")
      : process.platform === "darwin"
        ? path.join(os.homedir(), "Library", "Caches", "ms-playwright")
        : path.join(os.homedir(), ".cache", "ms-playwright"));
  if (!existsSync(root)) return false;
  return readdirSync(root).some((entry) => entry.startsWith("chromium"));
}

/**
 * The explicit override, then the project's own installation (the version in the lockfile, the
 * one @axe-core/playwright resolves too); a fallback only when neither exists.
 */
function chooseCandidate() {
  const preferred = [
    process.env.PLAYWRIGHT_CLI,
    path.join(frontendDir, "node_modules", "playwright", "cli.js"),
  ];
  for (const cliPath of preferred) {
    if (cliPath && existsSync(cliPath)) {
      return { cliPath: path.resolve(cliPath), version: versionOf(cliPath) };
    }
  }
  return rankCandidates(collectFallbacks())[0];
}

const chosen = chooseCandidate();
if (chosen === undefined) {
  console.error(
    "No Playwright installation found.\n" +
      "Run `pnpm install` in frontend/ (Playwright is a development dependency), " +
      "or set PLAYWRIGHT_CLI.",
  );
  process.exit(1);
}

const cli = chosen.cliPath;
const packageDir = path.dirname(cli);
const nodeModules = path.dirname(packageDir);
const version = chosen.version;

console.error(`[playwright] using ${version} from ${packageDir}`);
ensureModuleLink(packageDir);

if (!hasChromium()) {
  console.error("[playwright] no browser build found; installing chromium…");
  execFileSync(process.execPath, [cli, "install", "chromium"], { stdio: "inherit" });
}

// The e2e stack is disposable: start every test run from an empty data directory, otherwise a
// preference or a board left behind by the previous run leaks into the next one. Set
// E2E_KEEP_DATA=1 to inspect a finished run's data instead.
if (process.argv[2] === "test" && process.env.E2E_KEEP_DATA !== "1") {
  rmSync(path.join(frontendDir, "e2e", ".data"), { recursive: true, force: true });
}

// The isolated stack's public address, the one a person opens it at (playwright.config.ts starts
// the frontend there), so every decision_link and ask_person's question carry a full address.
const frontendPort = process.env.E2E_FRONTEND_PORT ?? "5273";

const env = {
  ...process.env,
  NODE_PATH: [nodeModules, process.env.NODE_PATH].filter(Boolean).join(path.delimiter),
  TRALALA_PUBLIC_URL: `http://127.0.0.1:${frontendPort}`,
  // Deciding in the editor is on in the isolated stack, so the journeys can give a key the right
  // and answer ask_person's form; a key without the right still sees everything as before.
  TRALALA_EDITOR_DECISIONS: "true",
};

const child = spawn(process.execPath, [cli, ...process.argv.slice(2)], {
  stdio: "inherit",
  cwd: frontendDir,
  env,
});

child.on("exit", (code) => process.exit(code ?? 1));
