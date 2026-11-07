/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  // Hide the Next.js dev-tools indicator (the "N" button, dev-only).
  devIndicators: false,
  // Optional legacy development proxy. Production Tasks/Overview use authenticated
  // server routes with DREAM_API_URL; do not enable this in the Compose web service.
  async rewrites() {
    const api = process.env.API_PROXY_TARGET;
    return api ? [{ source: "/api/:path*", destination: `${api}/api/:path*` }] : [];
  },
};

export default nextConfig;
