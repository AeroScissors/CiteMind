// All requests go through the Next.js server route at /api/proxy, which adds
// the API token on the server so it never reaches the browser.
export const API = "/api/proxy";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function parse(res: Response) {
  if (res.status === 204) return null;
  const text = await res.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  if (!res.ok) {
    const detail =
      body && typeof body === "object" && "detail" in body
        ? typeof (body as { detail: unknown }).detail === "string"
          ? (body as { detail: string }).detail
          : JSON.stringify((body as { detail: unknown }).detail)
        : `Request failed (${res.status})`;
    throw new ApiError(res.status, detail);
  }
  return body;
}

export async function get<T = unknown>(path: string): Promise<T> {
  return (await parse(await fetch(`${API}${path}`, { cache: "no-store" }))) as T;
}

export async function send<T = unknown>(method: "POST" | "PATCH" | "PUT" | "DELETE", path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${API}${path}`, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return (await parse(res)) as T;
}

export const fetcher = (path: string) => get(path);

/** Read a server-sent event stream with fetch (EventSource cannot be used
 * through the proxy with custom headers and gives no error detail). */
export async function streamEvents(
  path: string,
  onMessage: (event: string, data: unknown, id?: string) => void,
  signal: AbortSignal,
) {
  const res = await fetch(`${API}${path}`, { signal, headers: { Accept: "text/event-stream" } });
  if (!res.ok || !res.body) throw new ApiError(res.status, "could not open the live stream");
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buf += decoder.decode(value, { stream: true });
    let idx: number;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      let event = "message";
      let data = "";
      let id: string | undefined;
      for (const line of chunk.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).trim();
        else if (line.startsWith("id:")) id = line.slice(3).trim();
      }
      if (!data) continue;
      try {
        onMessage(event, JSON.parse(data), id);
      } catch {
        /* ignore malformed chunk */
      }
    }
  }
}
