import type { NextConfig } from "next";
import { existsSync } from "node:fs";
import path from "node:path";

// Next.js only loads .env files from this folder, so share the repo root's .env
// with the backend. Variables that are already set keep their value.
const rootEnvFile = path.resolve(__dirname, "../.env");
if (existsSync(rootEnvFile)) process.loadEnvFile(rootEnvFile);

const nextConfig: NextConfig = {
  // The MongoDB driver opens raw sockets and ships optional native bits; keep
  // it out of the server bundle and load it from node_modules at runtime.
  serverExternalPackages: ["mongodb"],
  // Pin the Turbopack root to the repository root (one level up). This keeps the
  // root explicit (no monorepo-lockfile guessing) while allowing imports from
  // the shared `locales/` folder that lives at the repo root.
  turbopack: {
    root: path.resolve(__dirname, ".."),
  },
};

export default nextConfig;
