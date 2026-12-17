// Server-side proxy to the FastAPI backend. Adds the API token from the
// server environment so it is never shipped to the browser, and streams
// responses (needed for live run progress).
import type { NextRequest } from "next/server";

const BACKEND = process.env.CITEMIND_API_URL ?? "http://localhost:8000";
const TOKEN = process.env.CITEMIND_API_TOKEN;
const PATH_OK = /^[A-Za-z0-9_\-/.]*$/;

async function forward(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const joined = path.join("/");
  if (!PATH_OK.test(joined) || joined.includes("..")) {
    return new Response(JSON.stringify({ detail: "bad path" }), { status: 400 });
  }
  const url = new URL(`/api/${joined}`, BACKEND);
  req.nextUrl.searchParams.forEach((v, k) => url.searchParams.append(k, v));
  const headers = new Headers();
  for (const h of ["content-type", "accept", "last-event-id"]) {
    const v = req.headers.get(h);
    if (v) headers.set(h, v);
  }
  if (TOKEN) headers.set("authorization", `Bearer ${TOKEN}`);
  const init: RequestInit & { duplex?: string } = { method: req.method, headers, cache: "no-store" };
  if (!["GET", "HEAD"].includes(req.method)) {
    init.body = await req.text();
  }
  let upstream: Response;
  try {
    upstream = await fetch(url, init);
  } catch {
    return new Response(JSON.stringify({ detail: `cannot reach the CiteMind API at ${BACKEND}. Is the backend running?` }), {
      status: 502,
      headers: { "content-type": "application/json" },
    });
  }
  const out = new Headers();
  const ct = upstream.headers.get("content-type");
  if (ct) out.set("content-type", ct);
  out.set("cache-control", "no-store");
  return new Response(upstream.body, { status: upstream.status, headers: out });
}

export const GET = forward;
export const POST = forward;
export const PATCH = forward;
export const PUT = forward;
export const DELETE = forward;
export const dynamic = "force-dynamic";
