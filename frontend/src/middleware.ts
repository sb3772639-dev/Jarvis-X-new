/**
 * Client-side route guard for the dashboard + security headers for pages.
 */
import { NextResponse, type NextRequest } from "next/server";

const PROTECTED = ["/dashboard"];

export function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;

  const needsAuth = PROTECTED.some((p) => pathname.startsWith(p));
  if (needsAuth) {
    // Token lives in localStorage — the dashboard layout performs the real
    // check; middleware only blocks obvious unauthenticated navigation with
    // no token marker cookie set at login time.
    const hasMarker = request.cookies.get("jx_auth")?.value === "1";
    if (!hasMarker) {
      const url = request.nextUrl.clone();
      url.pathname = "/login";
      url.searchParams.set("next", pathname);
      return NextResponse.redirect(url);
    }
  }

  const res = NextResponse.next();
  res.headers.set("X-Content-Type-Options", "nosniff");
  res.headers.set("X-Frame-Options", "DENY");
  res.headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
  return res;
}

export const config = {
  matcher: ["/dashboard/:path*", "/login", "/register"],
};
