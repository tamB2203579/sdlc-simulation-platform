import type { NextConfig } from "next";
import { existsSync } from "node:fs";
import path from "node:path";

// Next.js only loads .env from this folder, so share the repo root's .env with the backend.
const rootEnvFile = path.resolve(__dirname, "../.env");
if (existsSync(rootEnvFile)) process.loadEnvFile(rootEnvFile);

const nextConfig: NextConfig = {
  // The MongoDB driver opens raw sockets and ships native bits; load it from node_modules at runtime.
  serverExternalPackages: ["mongodb"],
  // Pin the Turbopack root to the repo root so imports from the shared `locales/` folder work.
  turbopack: {
    root: path.resolve(__dirname, ".."),
  },
};

export default nextConfig;
