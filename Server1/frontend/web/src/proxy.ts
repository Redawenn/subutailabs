import { clerkMiddleware, createRouteMatcher } from "@clerk/nextjs/server";
import { NextResponse } from "next/server";

const ADMIN_INTERNAL_ROUTE = "/internal-admin-panel";
const ADMIN_REWRITE_HEADER = "x-admin-slug-rewrite";

function normalizeAdminSlugPath(raw: string | undefined): string {
  const slug = String(raw || "").trim().replace(/^\/+|\/+$/g, "");
  if (!slug) {
    return "";
  }
  if (!/^[A-Za-z0-9][A-Za-z0-9_-]{2,128}$/.test(slug)) {
    return "";
  }
  return `/${slug}`;
}

const ADMIN_PANEL_SLUG_PATH = normalizeAdminSlugPath(process.env.ADMIN_PANEL_SLUG);

const isProtectedRoute = createRouteMatcher([
  "/overview(.*)",
  "/runs(.*)",
  "/new-run(.*)",
  "/datasets(.*)",
  "/features(.*)",
  "/labels(.*)",
  "/models(.*)",
  "/strategies(.*)",
  "/usage(.*)"
]);

export default clerkMiddleware(async (auth, req) => {
  const pathname = req.nextUrl.pathname;

  const shouldRewriteAdminSlug =
    ADMIN_PANEL_SLUG_PATH &&
    ADMIN_PANEL_SLUG_PATH !== ADMIN_INTERNAL_ROUTE &&
    (pathname === ADMIN_PANEL_SLUG_PATH || pathname.startsWith(`${ADMIN_PANEL_SLUG_PATH}/`));

  if (shouldRewriteAdminSlug) {
    const rewritten = req.nextUrl.clone();
    const suffix = pathname.slice(ADMIN_PANEL_SLUG_PATH.length);
    rewritten.pathname = `${ADMIN_INTERNAL_ROUTE}${suffix}`;
    const requestHeaders = new Headers(req.headers);
    requestHeaders.set(ADMIN_REWRITE_HEADER, "1");
    return NextResponse.rewrite(rewritten, {
      request: {
        headers: requestHeaders
      }
    });
  }

  if (isProtectedRoute(req)) {
    await auth.protect();
  }
});

export const config = {
  matcher: [
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    "/(api|trpc)(.*)"
  ]
};
