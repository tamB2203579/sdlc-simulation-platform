import type { NextConfig } from "next";
import path from "node:path";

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
