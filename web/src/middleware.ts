import { NextResponse, type NextRequest } from "next/server";

// Optional start-page HTTP Basic Auth gate. Active only when both SITE_GATE_USER and
// SITE_GATE_PASSWORD are set (e.g. on Vercel); local dev and unset environments are open.
// Only the start page ("/") is gated; all other routes pass through directly.
export function middleware(req: NextRequest) {
  const { pathname } = req.nextUrl;
  if (pathname !== "/") return NextResponse.next();

  const user = process.env.SITE_GATE_USER;
  const pass = process.env.SITE_GATE_PASSWORD;
  if (!user || !pass) return NextResponse.next();

  const header = req.headers.get("authorization") ?? "";
  if (header.startsWith("Basic ")) {
    try {
      const [u, ...rest] = atob(header.slice(6)).split(":");
      if (u === user && rest.join(":") === pass) return NextResponse.next();
    } catch {
      /* fall through to challenge */
    }
  }
  return new NextResponse("Authentication required", {
    status: 401,
    headers: { "WWW-Authenticate": 'Basic realm="ZeroLeak", charset="UTF-8"' },
  });
}

export const config = {
  matcher: ["/"],
};
