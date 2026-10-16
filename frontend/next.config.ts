import type { NextConfig } from "next";
import path from "node:path";

const nextConfig: NextConfig = {
  // Pin the Turbopack root to this app so Next doesn't guess the workspace
  // root from the monorepo lockfile at the repository root.
  turbopack: {
    root: path.resolve(__dirname),
  },
};

export default nextConfig;
