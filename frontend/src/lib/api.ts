/**
 * Server-side client for the FastAPI backend.
 *
 * The `server-only` import makes it a build error to pull this module into a
 * client component. That enforces the intended request path:
 *
 *     Browser -> Next.js (server) -> FastAPI -> PostgreSQL
 *
 * The browser never talks to FastAPI directly and never sees provider
 * credentials, so `API_BASE_URL` is intentionally NOT a NEXT_PUBLIC_ variable.
 */
import "server-only";

import { ATTEMPT_TIMEOUT_MS, isNextBailout, isTransient, withRetries } from "@/lib/api-retry";
import { buildTokenHeader, isBuildPhase } from "@/lib/build-access";
import { serviceHeaders } from "@/lib/caller";
import type { ApiErrorBody } from "@/types/api";

/**
 * How long to wait for the API.
 *
 * Eight seconds was too short for the deployment this actually runs on. The
 * backend sits on a free tier that sleeps after fifteen minutes idle and takes
 * roughly fifty to wake, so the first request after a quiet spell timed out -
 * and every caller turned that into "there is nothing here". A visitor was
 * told a real footballer did not exist because the server was asleep.
 *
 * Thirty seconds covers a warm backend comfortably and most of a cold start.
 * What it cannot cover now fails honestly rather than quietly: see
 * `nullIfMissing` in `players.ts`.
 */
const DEFAULT_TIMEOUT_MS = 30_000;

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string,
    /** Whatever the envelope carried beside the code — a length, a count. */
    readonly details: Record<string, unknown> = {},
    /** What `fetch` threw, when there was one; the retry reads it. */
    cause?: unknown,
  ) {
    super(message, cause === undefined ? undefined : { cause });
    this.name = "ApiError";
  }
}

/** The FastAPI origin. Exported for callers that fetch a non-JSON body. */
export function baseUrl(): string {
  const url = process.env.API_BASE_URL;
  if (!url) {
    throw new Error(
      "API_BASE_URL is not set. Copy frontend/.env.local.example to frontend/.env.local.",
    );
  }
  return url.replace(/\/+$/, "");
}

interface ApiFetchOptions {
  /** Seconds to cache the response. Omit for always-fresh reads. */
  revalidate?: number;
  signalTimeoutMs?: number;
  /** Defaults to GET. */
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  /** JSON body, for the search endpoints that take a filter object. */
  body?: unknown;
  /**
   * Raw `Cookie` header to forward to FastAPI.
   *
   * The browser's session cookie is set on the Next.js origin, so it never
   * reaches FastAPI on its own. Authenticated calls have to relay it
   * explicitly, and only the calls that need it do — a request that does not
   * pass this sends no session at all.
   */
  cookie?: string;
  /** Statuses to treat as a parseable answer rather than an error. */
  acceptStatuses?: number[];
  /**
   * Cache tags, so a successful data load can invalidate everything that came
   * from it in one call rather than waiting out each entry's hour.
   */
  tags?: string[];
  /**
   * Whether this call may identify itself as the deploy.
   *
   * Opt-in, and only honoured during `next build`. Set it on calls that static
   * generation makes; leave it off everywhere else. See
   * `buildTokenHeader` in `build-access.ts` for why asking is not enough.
   */
  buildAccess?: boolean;
  /**
   * Extra request headers. Today only the sign-in caller headers
   * (`callerHeaders` in `caller.ts`); kept generic so it is not a second
   * `cookie`-style special case.
   */
  headers?: Record<string, string>;
}

export interface ApiResponse<T> {
  data: T;
  status: number;
  /** `Set-Cookie` values from FastAPI, for the caller to relay onward. */
  setCookie: string[];
}

/**
 * Fetch and parse a JSON endpoint, normalising backend error envelopes into
 * `ApiError`. Network and timeout failures surface as `ApiError` with status 0
 * so callers have a single failure type to handle.
 */
export async function apiFetch<T>(path: string, options: ApiFetchOptions = {}): Promise<T> {
  return (await apiFetchWithHeaders<T>(path, options)).data;
}

/**
 * As `apiFetch`, but also returns the status and any `Set-Cookie` FastAPI
 * issued. Sign-in needs both: the session token exists only in that header —
 * deliberately, since putting it in the JSON body would expose it to any
 * client-side code that renders the response.
 */
export async function apiFetchWithHeaders<T>(
  path: string,
  options: ApiFetchOptions = {},
): Promise<ApiResponse<T>> {
  // While `next build` prerenders thousands of pages, one stalled request must
  // not fail the deploy. Only a GET, and only then: see `api-retry.ts`.
  if ((options.method ?? "GET") !== "GET" || !isBuildPhase()) {
    return fetchOnce<T>(path, options);
  }
  const attempt = {
    ...options,
    signalTimeoutMs: Math.min(options.signalTimeoutMs ?? DEFAULT_TIMEOUT_MS, ATTEMPT_TIMEOUT_MS),
  };
  // Logged, because a retry that works is silent: without these lines a build
  // that passed cannot say whether the retry or luck passed it. No query string
  // and no URL, only the path and the error code.
  const where = path.split("?")[0];
  return withRetries(() => fetchOnce<T>(path, attempt), {
    retryable: (error) =>
      error instanceof ApiError && !isNextBailout(error.cause) && isTransient(error.status),
    onRetry: (retryNumber, error, waitMs) =>
      console.warn(
        `[api-retry] GET ${where} failed (${error instanceof ApiError ? error.code : "unknown"}); ` +
          `retry ${retryNumber} in ${waitMs / 1000}s`,
      ),
    onRecovered: (retries) =>
      console.warn(
        `[api-retry] GET ${where} answered after ${retries} retr${retries === 1 ? "y" : "ies"}`,
      ),
  });
}

async function fetchOnce<T>(path: string, options: ApiFetchOptions): Promise<ApiResponse<T>> {
  const { revalidate, signalTimeoutMs = DEFAULT_TIMEOUT_MS, method = "GET", body } = options;
  const url = `${baseUrl()}${path.startsWith("/") ? path : `/${path}`}`;

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers: {
        Accept: "application/json",
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(options.cookie ? { Cookie: options.cookie } : {}),
        ...buildTokenHeader(options.buildAccess),
        ...serviceHeaders(),
        ...(options.headers ?? {}),
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      signal: AbortSignal.timeout(signalTimeoutMs),
      // Only a plain GET may be cached. A POST is a search here rather than a
      // mutation, but the body decides the result and Next keys its cache on
      // the URL alone; and a cookie-bearing response is specific to one
      // signed-in person, so it must never enter a shared cache either.
      ...(revalidate === undefined || method !== "GET" || options.cookie
        ? { cache: "no-store" }
        : { next: { revalidate, ...(options.tags ? { tags: options.tags } : {}) } }),
    });
  } catch (cause) {
    const reason = cause instanceof Error ? cause.message : "unknown error";
    // A timeout and an unreachable host both end up here and are different
    // things to tell a reader: one means the answer was too slow, the other
    // that nothing answered at all. They were collapsed into one code, so a
    // page could only say "the API did not respond" for both.
    const timedOut = cause instanceof Error && cause.name === "TimeoutError";
    throw new ApiError(
      `Could not reach the API at ${url}: ${reason}`,
      0,
      timedOut ? "timeout" : "network_error",
      {},
      cause,
    );
  }

  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      throw new ApiError(
        "API returned a malformed JSON response.",
        response.status,
        "bad_response",
      );
    }
  }

  const accepted = response.ok || (options.acceptStatuses?.includes(response.status) ?? false);
  if (!accepted) {
    const body = parsed as ApiErrorBody | null;
    throw new ApiError(
      body?.error?.message ?? `Request failed with status ${response.status}.`,
      response.status,
      body?.error?.code ?? "http_error",
      body?.error?.details ?? {},
    );
  }

  return { data: parsed as T, status: response.status, setCookie: response.headers.getSetCookie() };
}
