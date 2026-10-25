/** @type {import('next').NextConfig} */
const nextConfig = {
  // Hide the Next.js dev-tools indicator (the "N" button, dev-only).
  devIndicators: false,
  // When the Python API is up, set NEXT_PUBLIC_API_URL (e.g. http://127.0.0.1:8000) and the
  // client in src/lib/api.ts fetches real data. Optionally proxy /api to avoid CORS in dev:
  async rewrites() {
    const api = process.env.API_PROXY_TARGET;
    return api ? [{ source: "/api/:path*", destination: `${api}/api/:path*` }] : [];
  },
};

export default nextConfig;
