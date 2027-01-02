// The typed API client, over the types generated from the backend's OpenAPI
// document (schema.d.ts, `npm run api:gen`). A model that changes in the backend
// changes these types, so drift is a compile error.
//
//   const jobs = await call(api.GET("/api/v1/jobs", { params: { query: { q } } }));
//
// The browser session sends the CSRF token on every write; a 401 outside the
// sign-in asks the shell to sign in again ("chai:unauthorized"); a failed
// request throws an ApiError built from the backend's Error model. Bytes
// (downloads and uploads with a grant) are plain fetch calls below.
import type { components, paths } from "./schema";

/** A response or request model of the API, by its schema name. */
export type Schema<Name extends keyof components["schemas"]> =
  components["schemas"][Name];
type ErrorBody = Schema<"ErrorBody">;
type Grant = Schema<"FileGrant"> | Schema<"OperationGrant">;

let csrfToken = "";
export let signedIn: string | null = null;
/** Whether a code signed this browser in: the server refuses it some operations (at_computer). */
export let onDevice = false;
/** Remember the session's CSRF token and whose workspace it opens (GET /api/v1/auth/session). */
export function setCsrf(
  value: string,
  workspace: string | null = null,
  device = false,
) {
  csrfToken = value;
  signedIn = workspace;
  onDevice = device;
}

/** A failed request: the backend's {code, status, message, details}. */
export class ApiError extends Error {
  status: number;
  code: string;
  details: unknown;
  constructor(body: Partial<ErrorBody>, status: number) {
    super(
      body.message ||
        (status >= 500
          ? "Something went wrong on the server. If you were saving, check what is stored before you try again."
          : `Request failed (${status})`),
    );
    this.status = body.status ?? status;
    this.code = body.code || "request_failed";
    this.details = body.details ?? null;
  }
  /** The record's current version, when a write conflicted with a newer one. */
  get currentVersion(): number | undefined {
    const details = this.details as { current_version?: number } | null;
    return details?.current_version;
  }
  /** Field errors of a validation failure, as "field: message". */
  get fields(): string[] {
    if (!Array.isArray(this.details)) return [];
    return this.details.map((item: { field?: unknown[]; message?: string }) => {
      const field = item.field
        ?.filter((part) => part !== "body" && part !== "query")
        .join(".");
      return `${field ? field + ": " : ""}${item.message?.replace(/^Value error, /, "") || "Invalid value."}`;
    });
  }
}

const READS = new Set(["GET", "HEAD", "OPTIONS"]);
const SIGN_IN = /\/auth\/(session|login|setup)$/;

/** Whether an answer refused the token, and the same workspace has another one now. */
async function renewed(request: Request, response: Response) {
  if (response.status !== 403 || !signedIn) return false;
  const refused = await failure(response.clone());
  if (refused.code !== "csrf") return false;
  const now = await fetch(new URL("/api/v1/auth/session", request.url), {
    credentials: "same-origin",
    signal: request.signal,
  }).then(
    (answer) => (answer.ok ? answer.json() : null),
    () => null,
  );
  if (!now?.authenticated || now.workspace !== signedIn) return false;
  csrfToken = now.csrf_token;
  return true;
}

/**
 * Send a request. A new sign-in in another window changes the token of this
 * one too: a write it refuses, which did nothing, is sent once more with the
 * new token, unless nobody or another workspace is signed in by then.
 */
async function send(request: Request) {
  // A day without a time is a day where the person is. A name the server does
  // not know counts as UTC there, so it keeps nobody out.
  request.headers.set(
    "X-Chai-Time-Zone",
    Intl.DateTimeFormat().resolvedOptions().timeZone,
  );
  if (READS.has(request.method)) return fetch(request);
  const again = request.clone();
  if (csrfToken) request.headers.set("X-CSRF-Token", csrfToken);
  const response = await fetch(request);
  if (!(await renewed(request, response))) return response;
  again.headers.set("X-CSRF-Token", csrfToken);
  return fetch(again);
}

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
/** The paths that know a method. */
type PathOf<M extends Method> = {
  [Path in keyof paths]: paths[Path] extends Record<Lowercase<M>, object>
    ? Path
    : never;
}[keyof paths];
/** A part of a request, which can be left out if nothing in it is needed. */
type Part<Name extends string, Value> =
  Partial<Value> extends Value
    ? { [Key in Name]?: Value }
    : { [Key in Name]: Value };
type Init<Operation> = { signal?: AbortSignal } & (Operation extends {
  parameters: infer Params;
}
  ? Part<"params", Params>
  : never) &
  (Operation extends { requestBody: { content: infer Content } }
    ? { body: Content[keyof Content] }
    : Operation extends { requestBody?: { content: infer Content } }
      ? { body?: Content[keyof Content] }
      : never);
type Json<Response> = Response extends {
  content: { "application/json": infer Body };
}
  ? Body
  : never;
/** What an operation sends back when it worked. */
type Result<Operation> = Operation extends { responses: infer Responses }
  ? Json<Responses[keyof Responses & (200 | 201 | 202)]>
  : never;
/** A response whose JSON is `Body`, if the request worked. */
interface Answer<Body> extends Response {
  json(): Promise<Body>;
}

const ORIGIN = typeof location === "undefined" ? "http://localhost" : "";

/** The function that sends the requests of one method. */
const requests =
  <M extends Method>(method: M) =>
  /** Send a request. The compiler checks its path, parameters and body. */
  async <Path extends PathOf<M>, Operation extends paths[Path][Lowercase<M>]>(
    path: Path,
    ...[init]: Partial<Init<Operation>> extends Init<Operation>
      ? [Init<Operation>?]
      : [Init<Operation>]
  ): Promise<Answer<Result<Operation>>> => {
    const { params, body, signal } =
      (init as
        | {
            params?: { path?: Record<string, string>; query?: object };
            body?: unknown;
            signal?: AbortSignal;
          }
        | undefined) ?? {};
    const query = new URLSearchParams();
    for (const [name, value] of Object.entries(params?.query ?? {}))
      for (const one of [value].flat())
        if (one != null) query.append(name, one);
    const search = query.toString();
    const headers = new Headers({ Accept: "application/json" });
    const file = body instanceof Blob;
    if (body !== undefined)
      headers.set(
        "Content-Type",
        file ? "application/octet-stream" : "application/json",
      );
    const response = await send(
      new Request(
        ORIGIN +
          path.replace(/\{(\w+)\}/g, (_, name) =>
            encodeURIComponent(params!.path![name]),
          ) +
          (search && `?${search}`),
        {
          method,
          credentials: "same-origin",
          headers,
          body: file ? body : JSON.stringify(body),
          signal,
        },
      ),
    );
    if (response.status === 401 && !SIGN_IN.test(path))
      window.dispatchEvent(new Event("chai:unauthorized"));
    return response;
  };

/** The client: `api.GET(path, { params, body, signal })`, read with `call`. */
export const api = {
  GET: requests("GET"),
  POST: requests("POST"),
  PUT: requests("PUT"),
  PATCH: requests("PATCH"),
  DELETE: requests("DELETE"),
};

/** The data of a response, or an ApiError. */
export async function call<Data>(pending: Promise<Answer<Data>>) {
  const response = await pending;
  // One that breaks off here is a lost connection, whatever its status was.
  const text = await response.text();
  if (!response.ok) throw errorOf(text, response.status);
  return (text ? JSON.parse(text) : undefined) as Data;
}

/** The most rows one list request returns. */
export const MAX_ROWS = 200;

/**
 * The first `limit` rows of a list (every row with Infinity), read MAX_ROWS
 * at a time. The first page gives the total and counts; a row that moved
 * between pages appears once.
 */
export async function readRows<Page extends { items: { id: string }[] }>(
  limit: number,
  read: (limit: number, offset: number) => Promise<Page>,
): Promise<Page> {
  const first = await read(Math.min(limit, MAX_ROWS), 0);
  if (first.items.length < MAX_ROWS) return first;
  const items = [...first.items];
  const seen = new Set(items.map((item) => item.id));
  for (let offset = MAX_ROWS; offset < limit; offset += MAX_ROWS) {
    const page = await read(Math.min(limit - offset, MAX_ROWS), offset);
    for (const item of page.items) {
      if (seen.has(item.id)) continue;
      seen.add(item.id);
      items.push(item);
    }
    if (page.items.length < MAX_ROWS) break;
  }
  return { ...first, items };
}

/** The error that the text of an answer names, or only its status. */
function errorOf(text: string, status: number) {
  let body: { error?: Partial<ErrorBody> } | null = null;
  try {
    body = JSON.parse(text);
  } catch {
    // The page of a proxy, or nothing.
  }
  return new ApiError(body?.error ?? {}, status);
}

/** The same for bytes and the token, where a text that breaks off counts as none. */
const failure = async (response: Response) =>
  errorOf(await response.text().catch(() => ""), response.status);

/** Download bytes (a backup, the export, a file's content) with the session. */
export async function download(path: string, init: RequestInit = {}) {
  const response = await send(
    new Request(new URL(path, location.origin), {
      ...init,
      credentials: "same-origin",
    }),
  );
  if (!response.ok) throw await failure(response);
  const disposition = response.headers.get("Content-Disposition") || "";
  const name =
    /filename\*=UTF-8''([^;]+)/.exec(disposition) ??
    /filename="?([^";]+)"?/.exec(disposition);
  return {
    blob: await response.blob(),
    filename: decodeURIComponent(name?.[1] ?? ""),
  };
}

/** Send or fetch bytes with a grant (files_reserve_upload, a revision's uploads). */
export async function transfer(grant: Grant, body?: Blob) {
  // Grants carry the public origin for agents; the dashboard keeps its own origin.
  const url = new URL(grant.url, location.origin);
  const response = await fetch(url.pathname + url.search, {
    method: grant.method,
    headers: grant.headers,
    body,
  });
  if (!response.ok) throw await failure(response);
  return response;
}

/** Offer a downloaded blob to the person as a file. */
export function save(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// A request cut off by leaving or reloading the page is not a failure: Safari
// rejects it as a TypeError ("Load failed") that nothing is left to handle.
// Those rejections, and every aborted request, are dropped quietly.
let leaving = false;
if (typeof window !== "undefined") {
  window.addEventListener("pagehide", () => (leaving = true));
  window.addEventListener("pageshow", () => (leaving = false));
  window.addEventListener("beforeunload", () => (leaving = true));
  window.addEventListener("unhandledrejection", (event) => {
    const reason = event.reason as { name?: string } | null;
    if (
      reason?.name === "AbortError" ||
      (leaving && reason instanceof TypeError)
    )
      event.preventDefault();
  });
}

/** After a restart, only reload into the workspace that requested the update. */
export async function sameWorkspace() {
  const session = (await call(
    api.GET("/api/v1/auth/session", { signal: AbortSignal.timeout(5000) }),
  )) as { authenticated?: boolean; workspace?: string };
  return (
    !!signedIn && !!session.authenticated && session.workspace === signedIn
  );
}
