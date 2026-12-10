"use server";

/**
 * Sign-in, registration and sign-out, as server actions.
 *
 * Actions rather than route handlers because the forms then work with
 * JavaScript unavailable: a plain `<form action={...}>` posts, the server
 * responds, the page re-renders. `useActionState` upgrades that to inline
 * errors when React has hydrated, but nothing depends on it.
 *
 * Every failure returns a message rather than throwing. An error boundary for
 * "that password is wrong" would replace the form the person needs to correct.
 */

import { headers } from "next/headers";
import { redirect } from "next/navigation";

import { ApiError, apiFetchWithHeaders } from "@/lib/api";
import { callerHeaders } from "@/lib/caller";
import { SESSION_MAX_AGE, adoptSession, clearSession, sessionHeader } from "@/lib/auth";
import { isEnabled, type Locale } from "@/i18n/config";
import { actionLocale, actionPath } from "@/i18n/redirect";
import { localePath } from "@/i18n/routing";
import type { FormState } from "@/lib/forms";
import type { AuthUser } from "@/types/api";

const GENERIC_FAILURE = "Something went wrong. Please try again.";

/** Where to send someone after signing in. Only same-site paths are honoured. */
function safeRedirect(value: FormDataEntryValue | null): string {
  const target = typeof value === "string" ? value : "";
  // An open redirect is the classic phishing lever on a sign-in form: the
  // link looks like ours and lands somewhere else. Only a rooted, single-slash
  // path is accepted, so "//evil.example" and "https://evil.example" are not.
  return /^\/(?!\/)/.test(target) ? target : "/";
}

function field(data: FormData, name: string): string {
  const value = data.get(name);
  return typeof value === "string" ? value : "";
}

/**
 * A failure as the form should report it: a sentence, and a code beside it.
 *
 * A server action cannot read a root parameter, so it has no dictionary. It
 * names the failure and the form says it in whichever language it is
 * rendering. The English sentence stays, as the fallback for a code nobody
 * has written copy for yet.
 */
function refusal(error: unknown): FormState {
  if (error instanceof ApiError) {
    // 0 is a network failure, whose message names the internal API URL. That
    // is useful in a log and not something to render to a visitor.
    if (error.status === 0) {
      return { error: "The service is unavailable right now.", errorCode: "auth_unavailable" };
    }
    // Two numbers a refusal can carry, and the form's sentence needs whichever
    // arrived: a password length rule, or the seconds left on the sign-in
    // throttle. A refusal that says "try again shortly" and cannot say when is
    // the reason to pass it through rather than drop it here.
    const length = error.details?.length;
    const retryAfter = error.details?.retry_after;
    const values: Record<string, number> = {};
    if (typeof length === "number") values.length = length;
    if (typeof retryAfter === "number") values.seconds = retryAfter;
    return {
      error: error.message,
      errorCode: error.code,
      ...(Object.keys(values).length > 0 ? { errorValues: values } : {}),
    };
  }
  return { error: GENERIC_FAILURE, errorCode: "auth_generic_failure" };
}

export async function signInAction(_previous: FormState, data: FormData): Promise<FormState> {
  const email = field(data, "email").trim();
  const password = field(data, "password");
  if (!email || !password) {
    return { error: "Enter your email and password.", errorCode: "auth_missing_credentials" };
  }

  try {
    const { setCookie, data } = await apiFetchWithHeaders<AuthUser>("/api/v1/auth/login", {
      method: "POST",
      body: { email, password },
      // Who is asking, so one visitor trying one password across many accounts
      // is counted as one. Registration forwards it too, for its own cap.
      headers: callerHeaders(await headers()),
    });
    await adoptSession(setCookie, SESSION_MAX_AGE, data);
  } catch (error) {
    return refusal(error);
  }

  redirect(await actionPath(safeRedirect(data.get("next"))));
}

/** The language of the page the form was on, which a cookie may not yet say. */
async function formLocale(data: FormData): Promise<Locale> {
  const stated = field(data, "locale");
  return isEnabled(stated) ? stated : await actionLocale();
}

/**
 * Step one of registration: an address, and nothing else.
 *
 * The backend answers the same way whether or not it has an account, so this
 * does too: always on to "check your email".
 */
export async function startRegistrationAction(
  _previous: FormState,
  data: FormData,
): Promise<FormState> {
  const email = field(data, "email").trim();
  if (!email) {
    return { error: "Enter your email address.", errorCode: "auth_missing_email" };
  }
  const locale = await formLocale(data);

  try {
    await apiFetchWithHeaders("/api/v1/auth/register/start", {
      method: "POST",
      body: { email, locale },
      // Who is asking, so the backend can cap the emails one visitor causes.
      headers: callerHeaders(await headers()),
    });
  } catch (error) {
    return refusal(error);
  }

  redirect(localePath(locale, "/register/check-email"));
}

export type LinkState = "valid" | "expired" | "used" | "invalid" | "unknown";

async function linkState(path: string, token: string): Promise<LinkState> {
  try {
    const { data } = await apiFetchWithHeaders<{ state: LinkState }>(path, {
      method: "POST",
      body: { token },
    });
    return data.state;
  } catch {
    return "unknown";
  }
}

/** What a registration link would do, without using it up. */
export async function checkRegistrationLinkAction(token: string): Promise<LinkState> {
  return linkState("/api/v1/auth/register/check", token);
}

/** The same for a password reset link. */
export async function checkResetLinkAction(token: string): Promise<LinkState> {
  return linkState("/api/v1/auth/password/check", token);
}

/** Ask for a reset link. The answer is the same whoever the address belongs to. */
export async function forgotPasswordAction(
  _previous: FormState,
  data: FormData,
): Promise<FormState> {
  const email = field(data, "email").trim();
  if (!email) {
    return { error: "Enter your email address.", errorCode: "auth_missing_email" };
  }
  const locale = await formLocale(data);

  try {
    await apiFetchWithHeaders("/api/v1/auth/password/forgot", {
      method: "POST",
      body: { email, locale },
      headers: callerHeaders(await headers()),
    });
  } catch (error) {
    return refusal(error);
  }

  redirect(localePath(locale, "/forgot-password?sent=1"));
}

export async function resetPasswordAction(
  _previous: FormState,
  data: FormData,
): Promise<FormState> {
  const password = field(data, "password");
  if (password !== field(data, "confirm_password")) {
    return { error: "The two new passwords do not match.", errorCode: "auth_new_passwords_differ" };
  }
  const locale = await formLocale(data);

  try {
    await apiFetchWithHeaders("/api/v1/auth/password/reset", {
      method: "POST",
      body: { token: field(data, "token"), password, locale },
    });
  } catch (error) {
    return refusal(error);
  }

  // Every session is gone on the server; this browser's cookie goes with them.
  await clearSession();
  redirect(localePath(locale, "/sign-in?reset=1"));
}

/** Step two: whoever holds the emailed link chooses the password. */
export async function completeRegistrationAction(
  _previous: FormState,
  data: FormData,
): Promise<FormState> {
  const password = field(data, "password");
  if (password !== field(data, "confirm_password")) {
    return { error: "The two passwords do not match.", errorCode: "auth_passwords_differ" };
  }

  try {
    const { setCookie, data: user } = await apiFetchWithHeaders<AuthUser>(
      "/api/v1/auth/register/complete",
      {
        method: "POST",
        body: {
          token: field(data, "token"),
          password,
          display_name: field(data, "display_name").trim() || null,
        },
      },
    );
    await adoptSession(setCookie, SESSION_MAX_AGE, user);
  } catch (error) {
    return refusal(error);
  }

  redirect(localePath(await formLocale(data), "/account?verified=1"));
}

/** Send the signed-in account a link proving it reads its address. */
export async function requestVerificationAction(
  _previous: FormState,
  data: FormData,
): Promise<FormState> {
  const locale = await formLocale(data);
  const cookie = await sessionHeader();
  if (!cookie) {
    return { error: "Your session has ended. Sign in again.", errorCode: "auth_session_ended" };
  }

  try {
    const { data: result } = await apiFetchWithHeaders<{ sent: boolean }>(
      "/api/v1/auth/verify-email/request",
      { method: "POST", cookie, body: { locale }, headers: callerHeaders(await headers()) },
    );
    if (!result.sent) {
      return { error: "The email could not be sent.", errorCode: "auth_email_not_sent" };
    }
  } catch (error) {
    return refusal(error);
  }

  redirect(localePath(locale, "/account?verification=sent"));
}

export async function confirmVerificationAction(
  _previous: FormState,
  data: FormData,
): Promise<FormState> {
  const cookie = await sessionHeader();
  if (!cookie) {
    return { error: "Your session has ended. Sign in again.", errorCode: "auth_session_ended" };
  }

  try {
    await apiFetchWithHeaders("/api/v1/auth/verify-email/confirm", {
      method: "POST",
      cookie,
      body: { token: field(data, "token") },
    });
  } catch (error) {
    return refusal(error);
  }

  redirect(localePath(await formLocale(data), "/account?verified=1"));
}

export async function signOutAction(): Promise<void> {
  const cookie = await sessionHeader();
  if (cookie) {
    try {
      await apiFetchWithHeaders("/api/v1/auth/logout", { method: "POST", cookie });
    } catch {
      // The backend being unreachable must not trap someone in a signed-in
      // state in their own browser. The local cookie goes either way; if the
      // server-side session survived, it expires on its own.
    }
  }
  await clearSession();
  redirect(await actionPath("/"));
}

export async function signOutEverywhereAction(): Promise<void> {
  const cookie = await sessionHeader();
  if (cookie) {
    try {
      await apiFetchWithHeaders("/api/v1/auth/logout-everywhere", { method: "POST", cookie });
    } catch {
      // As above.
    }
  }
  await clearSession();
  redirect(await actionPath("/"));
}

/**
 * Erase the signed-in account and everything in it. There is no undo.
 *
 * The password is asked for again, as the backend requires: a session alone may
 * change this account but may not destroy it. A wrong one comes back as the
 * same generic refusal as at sign-in, and counts toward the same throttle.
 */
export async function deleteAccountAction(
  _previous: FormState,
  data: FormData,
): Promise<FormState> {
  const password = field(data, "password");
  if (!password) {
    return {
      error: "Enter your password to delete the account.",
      errorCode: "auth_missing_delete",
    };
  }

  const cookie = await sessionHeader();
  if (!cookie) {
    return { error: "Your session has ended. Sign in again.", errorCode: "auth_session_ended" };
  }

  try {
    await apiFetchWithHeaders("/api/v1/auth/me", {
      method: "DELETE",
      cookie,
      body: { password },
    });
  } catch (error) {
    return refusal(error);
  }

  // The row and its sessions are gone; this drops the cookies that would
  // otherwise be presented once more and refused.
  await clearSession();
  redirect(await actionPath("/sign-in?deleted=1"));
}

export async function changePasswordAction(
  _previous: FormState,
  data: FormData,
): Promise<FormState> {
  const current = field(data, "current_password");
  const next = field(data, "new_password");
  const confirm = field(data, "confirm_password");

  if (!current || !next) {
    return {
      error: "Enter your current password and a new one.",
      errorCode: "auth_missing_change",
    };
  }
  if (next !== confirm) {
    return { error: "The two new passwords do not match.", errorCode: "auth_new_passwords_differ" };
  }

  const cookie = await sessionHeader();
  if (!cookie) {
    return { error: "Your session has ended. Sign in again.", errorCode: "auth_session_ended" };
  }

  try {
    await apiFetchWithHeaders("/api/v1/auth/change-password", {
      method: "POST",
      cookie,
      body: { current_password: current, new_password: next },
    });
  } catch (error) {
    return refusal(error);
  }

  // Changing a password ends every session, this one included — that is the
  // point of the action. Clearing the cookie here keeps the browser honest
  // about it instead of leaving a token the backend has already revoked.
  await clearSession();
  redirect(await actionPath("/sign-in?changed=1"));
}
