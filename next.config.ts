import type { NextConfig } from "next";

const config: NextConfig = {
  agentRules: false,
  experimental: { agentUpgrade: false },
  // Lets a hosted dev preview (set PREVIEW_HOST_SUFFIX) load dev assets. Unused on your own machine.
  allowedDevOrigins: process.env.PREVIEW_HOST_SUFFIX ? [`*${process.env.PREVIEW_HOST_SUFFIX}`] : [],
  async rewrites() {
    return [{ source: "/demo", destination: "/demo/index.html" }];
  },
};
export default config;
