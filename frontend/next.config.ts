import type { NextConfig } from "next";
import { existsSync } from "node:fs";
import path from "node:path";

// Next.js only loads .env from this folder, so share the repo root's .env with the backend.
const rootEnvFile = path.resolve(__dirname, "../.env");
if (existsSync(rootEnvFile)) process.loadEnvFile(rootEnvFile);

const dockerBuild = process.env.DOCKER_BUILD === "1";

// Rewrites are baked in at build time: a Docker build uses the compose service names, a local run may override them in .env.
function target(envName: string, dockerUrl: string, localUrl: string): string {
  return process.env[envName]?.trim().replace(/\/$/, "") || (dockerBuild ? dockerUrl : localUrl);
}

const flask = target("BACKEND_INTERNAL_URL", "http://backend:5000", "http://localhost:5000");
const plantuml = target("PLANTUML_INTERNAL_URL", "http://plantuml:8080", "http://localhost:8080");
const drawio = target("DRAWIO_INTERNAL_URL", "http://drawio:8080/drawio", "http://localhost:8081/drawio");

const projectRoot = dockerBuild ? path.resolve(__dirname, "..") : __dirname;

const nextConfig: NextConfig = {
  ...(dockerBuild && {
    output: "standalone",
    outputFileTracingRoot: projectRoot,
  }),
  // Cloudflare compresses at the edge; gzip here would only hold back streamed chunks.
  compress: !dockerBuild,
  poweredByHeader: false,
  turbopack: { root: projectRoot },
  // Draw.io resolves relative assets from the directory URL.
  skipTrailingSlashRedirect: true,
  experimental: {
    // Only nudge coding agents about Next.js security upgrades.
    agentUpgrade: "security",
    proxyClientMaxBodySize: "50mb",
    // Cloudflare ends a response with no bytes after 100 s (524), so behind the tunnel the lower limit wins.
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
};

export default nextConfig;
