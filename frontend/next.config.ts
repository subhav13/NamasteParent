import type { NextConfig } from "next";

// Plain files, so that any static host can serve the dashboard: Cloudflare Pages, for one.
const nextConfig: NextConfig = { output: "export" };

export default nextConfig;
