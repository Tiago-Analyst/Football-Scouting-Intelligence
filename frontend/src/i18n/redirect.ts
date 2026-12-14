import { cookies, headers } from "next/headers";

import { DEFAULT_LOCALE, isEnabled, LOCALE_COOKIE, type Locale } from "./config";
import { localeOf, localePath } from "./routing";

/**
 * Redirecting without losing the language.
 *
 * `redirect("/sign-in")` from a page under `[lang]` sends a Portuguese reader
 * to a path with no locale in it. The proxy then picks one from the cookie or
 * from `Accept-Language`, which is usually right and sometimes is not: a
 * reader who opened `/pt/...` from a shared link has stated a language in the
 * URL and has no cookie saying so. They landed in English, mid-flow, with the
 * page they asked for behind them.
 *
 * `localePath` already exists for links. These are the same rule for the other
 * way a reader moves between pages.
 */

/**
 * The locale a Server Action should redirect into.
 *
 * An action cannot read a root parameter — `next/root-params` is for Server
 * Components — so it reads the language of the page that called it from the
 * Referer. The cookie is only the fallback: only the selector writes it, so a
 * reader who arrived on a `/pt/...` link has none.
 */
export async function actionLocale(): Promise<Locale> {
  const referer = (await headers()).get("referer");
  const page = referer && URL.canParse(referer) ? localeOf(new URL(referer).pathname) : null;
  if (page && isEnabled(page)) return page;

  const stored = (await cookies()).get(LOCALE_COOKIE)?.value;
  return stored && isEnabled(stored) ? stored : DEFAULT_LOCALE;
}

/** `/shortlists` from an action in Portuguese -> `/pt/shortlists`. */
export async function actionPath(path: string): Promise<string> {
  return localePath(await actionLocale(), path);
}
