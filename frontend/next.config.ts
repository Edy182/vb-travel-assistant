import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // API calls are handled by route handlers in src/app/api/[...path]/route.ts
  // and src/app/login-api/route.ts — no rewrites needed
};

export default nextConfig;
