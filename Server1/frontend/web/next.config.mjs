/** @type {import('next').NextConfig} */
function parseOrigin(rawValue) {
  const value = String(rawValue || "").trim();
  if (!value) {
    return "";
  }
  try {
    return new URL(value).origin;
  } catch {
    return "";
  }
}

const connectSrcEntries = new Set(["'self'", "https:", "wss:"]);
const apiOrigin = parseOrigin(process.env.NEXT_PUBLIC_API_BASE_URL);
if (apiOrigin) {
  connectSrcEntries.add(apiOrigin);
}
if (process.env.NODE_ENV !== "production") {
  connectSrcEntries.add("http://localhost:8000");
  connectSrcEntries.add("http://127.0.0.1:8000");
  connectSrcEntries.add("ws://localhost:3000");
  connectSrcEntries.add("ws://127.0.0.1:3000");
}
const connectSrcDirective = `connect-src ${Array.from(connectSrcEntries).join(" ")}`;

const CONTENT_SECURITY_POLICY = [
  "default-src 'self'",
  "script-src 'self' 'unsafe-inline' 'unsafe-eval' https:",
  "worker-src 'self' blob:",
  "style-src 'self' 'unsafe-inline' https:",
  "img-src 'self' data: blob: https:",
  "font-src 'self' data: https:",
  connectSrcDirective,
  // Clerk bot protection (Cloudflare Turnstile) and Clerk components load iframes.
  // Without frame-src it falls back to default-src 'self' and these iframes are blocked (Turnstile 300030).
  "frame-src 'self' https://challenges.cloudflare.com https://*.clerk.accounts.dev",
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "object-src 'none'"
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: CONTENT_SECURITY_POLICY },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=(), usb=(), browsing-topics=()" }
];

// Comma-separated list of hosts allowed to reach the dev server from other devices on the LAN.
// Example (.env): ALLOWED_DEV_ORIGINS=192.168.1.10,my-laptop.local
const allowedDevOrigins = String(process.env.ALLOWED_DEV_ORIGINS || "")
  .split(",")
  .map((item) => item.trim())
  .filter(Boolean);

const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  allowedDevOrigins,
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: securityHeaders
      }
    ];
  }
};

export default nextConfig;
