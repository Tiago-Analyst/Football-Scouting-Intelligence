/**
 * Retrying a read during `next build`.
 *
 * Its own module, free of `server-only`, so the rule can be tested directly.
 *
 * Why it exists: static generation fetches ~2,000 profiles from the API in one
 * worker, and a single request that stalls used to fail the whole deploy after
 * twenty minutes of work (Vercel, 2 December 2026: one profile timed out and
 * `next build` exited). A stall is brief and the next request answers, so the
 * read is tried again instead.
 *
 * The budget is deliberate. Next gives one page 60 seconds
 * (`staticPageGenerationTimeout`), so three attempts of at most 15 seconds with
 * waits of 1 and 3 seconds in between come to 49 seconds at worst, inside it.
 * Only a plain GET is retried, and only while building: a visitor's request is
 * never delayed by this, and a write is never repeated.
 */

/** Waits before the 2nd and 3rd attempt. Three attempts in all. */
export const RETRY_DELAYS_MS: readonly number[] = [1_000, 3_000];

/** The longest one attempt may take while retrying, so three fit in a page's 60s. */
export const ATTEMPT_TIMEOUT_MS = 15_000;

/** Gateway answers a backend gives while it restarts or is overloaded. */
const TRANSIENT_STATUSES: readonly number[] = [502, 503, 504];

/** A failure worth another try: nothing answered, or a gateway said "not now". */
export function isTransient(status: number): boolean {
  return status === 0 || TRANSIENT_STATUSES.includes(status);
}

/**
 * Next's own signal that a route cannot be prerendered, not a failure to retry.
 *
 * During `next build`, an uncached `fetch` in a route being prerendered throws
 * a `DynamicServerError` (digest `DYNAMIC_SERVER_USAGE`) so that Next can mark
 * the route dynamic. It is thrown by `fetch` itself, no request is made, and
 * repeating it cannot change the answer. Seen in the build log of 2 December
 * 2026: `/data-quality` and `/health`, the two uncached calls, "failed" three
 * times each and cost seconds in retries that were never going to work.
 */
export function isNextBailout(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    "digest" in error &&
    error.digest === "DYNAMIC_SERVER_USAGE"
  );
}

interface RetryOptions {
  /** Whether this error deserves another attempt. */
  retryable: (error: unknown) => boolean;
  delaysMs?: readonly number[];
  /** Injected so a test does not wait. */
  sleep?: (ms: number) => Promise<void>;
  /** Called before each wait, so a build log can say a retry happened. */
  onRetry?: (retryNumber: number, error: unknown, waitMs: number) => void;
  /** Called once when an attempt succeeds after at least one retry. */
  onRecovered?: (retries: number) => void;
}

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** Run `attempt`, again after each wait while it fails in a way worth retrying. */
export async function withRetries<T>(
  attempt: () => Promise<T>,
  { retryable, delaysMs = RETRY_DELAYS_MS, sleep = wait, onRetry, onRecovered }: RetryOptions,
): Promise<T> {
  for (let tried = 0; ; tried++) {
    try {
      const result = await attempt();
      if (tried > 0) onRecovered?.(tried);
      return result;
    } catch (error) {
      // The last attempt's failure is the answer; so is any failure that a
      // second try would only repeat.
      if (tried >= delaysMs.length || !retryable(error)) throw error;
      onRetry?.(tried + 1, error, delaysMs[tried]);
      await sleep(delaysMs[tried]);
    }
  }
}
