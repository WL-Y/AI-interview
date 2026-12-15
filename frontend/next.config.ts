import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  // Proxy API calls to the Python backend during development
  async rewrites() {
    const backendUrl = (process.env.BACKEND_URL || "http://localhost:8000").replace(/\/$/, "");
    return [
      {
        source: "/api/:path*",
        destination: `${backendUrl}/api/:path*`,
      },
    ];
  },
  // Allow long-running API calls (LLM generation can take 30-60s)
  experimental: {
    proxyTimeout: 120_000, // 2 minutes for LLM batch operations
  },
};

export default nextConfig;
