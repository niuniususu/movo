#!/usr/bin/env node
// Build the SDK (TypeScript -> ESM + .d.ts) with zero runtime dependencies.
//
// TypeScript itself is a devDependency. When `sdk/node_modules` has not been
// installed, the script reuses the TypeScript already vendored by the MOVO
// web apps, so the SDK can be built without any package download.
import { existsSync, rmSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const sdkDir = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const noEmit = process.argv.includes("--noEmit");

const tscCandidates = [
  process.env.MOVO_TSC,
  join(sdkDir, "node_modules", "typescript", "bin", "tsc"),
  join(sdkDir, "..", "apps", "user-web", "node_modules", "typescript", "bin", "tsc"),
  join(sdkDir, "..", "apps", "admin-web", "node_modules", "typescript", "bin", "tsc"),
].filter(Boolean);

const tsc = tscCandidates.find((candidate) => existsSync(candidate));
if (!tsc) {
  console.error(
    "typescript not found. Run `pnpm install` inside sdk/, or point MOVO_TSC at a typescript/bin/tsc file.",
  );
  process.exit(1);
}

if (!noEmit) {
  rmSync(join(sdkDir, "dist"), { recursive: true, force: true });
}

const args = [tsc, "-p", join(sdkDir, "tsconfig.json"), ...(noEmit ? ["--noEmit"] : [])];
console.log(`[movo-sdk] ${process.execPath} ${tsc} ${noEmit ? "--noEmit" : "-p tsconfig.json"}`);
const result = spawnSync(process.execPath, args, { cwd: sdkDir, stdio: "inherit" });
process.exit(result.status ?? 1);
