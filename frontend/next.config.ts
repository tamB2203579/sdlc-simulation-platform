import type { NextConfig } from "next";
import path from "node:path";

const nextConfig: NextConfig = {
  // Pin the Turbopack root to the repository root (one level up). This keeps the
  // root explicit (no monorepo-lockfile guessing) while allowing imports from
  // the shared `locales/` folder that lives at the repo root.
  turbopack: {
    root: path.resolve(__dirname, ".."),
  },
};

export default nextConfig;
