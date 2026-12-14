// Production: static export to ./out, served by the Python server on 127.0.0.1:8787 (one port, one tunnel).
// Dev (`npm run dev`): proxies /api to the Python server.
const dev = process.env.NODE_ENV !== "production";
export default dev
  ? { async rewrites() { return [{ source: "/api/:path*", destination: "http://127.0.0.1:8787/api/:path*" }]; } }
  : { output: "export", images: { unoptimized: true }, assetPrefix: "." }; // relative assets: works at / or behind a proxy prefix
