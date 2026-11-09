import type { NextConfig } from "next";
import { existsSync } from "node:fs";
import path from "node:path";

// Next.js only loads .env from this folder, so share the repo root's .env with the backend.
const rootEnvFile = path.resolve(__dirname, "../.env");
if (existsSync(rootEnvFile)) process.loadEnvFile(rootEnvFile);

const dockerBuild = process.env.DOCKER_BUILD === "1";
const flask = process.env.BACKEND_INTERNAL_URL?.trim().replace(/\/$/, "") ||
  (dockerBuild ? "http://backend:5000" : "http://localhost:5000");
const plantuml = dockerBuild ? "http://plantuml:8080" : "http://localhost:8080";
const drawio = dockerBuild ? "http://drawio:8080/drawio" : "http://localhost:8081/drawio";

const nextConfig: NextConfig = {
  ...(dockerBuild && {
    output: "standalone",
    outputFileTracingRoot: path.resolve(__dirname, ".."),
  }),
  // Draw.io resolves relative assets from the directory URL.
  skipTrailingSlashRedirect: true,
  experimental: {
    proxyClientMaxBodySize: "50mb",
    proxyTimeout: 180_000,
  },
  async rewrites() {
    return [
      { source: "/flask/api/:path*", destination: `${flask}/api/:path*` },
      { source: "/plantuml/svg/:diagram", destination: `${plantuml}/svg/:diagram` },
      { source: "/drawio/", destination: `${drawio}/` },
      { source: "/drawio/:path+", destination: `${drawio}/:path+` },
    ];
  },
  // The MongoDB driver opens raw sockets and ships native bits; load it from node_modules at runtime.
  serverExternalPackages: ["mongodb"],
  // Pin the Turbopack root to the repo root so imports from the shared `locales/` folder work.
  turbopack: {
    root: path.resolve(__dirname, ".."),
  },
};

export default nextConfig;
