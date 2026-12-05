import type { NextConfig } from "next";

// Same-origin proxy: the browser calls /api/* on the web origin, so the
// httpOnly session cookie is first-party even when the API runs elsewhere.
const BACKEND_URL = (process.env.BACKEND_URL ?? "http://localhost:8000").replace(/\/$/, "");

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Optional: build into another folder so a build can run beside `next dev`.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND_URL}/api/:path*` }];
  },
};

export default nextConfig;
