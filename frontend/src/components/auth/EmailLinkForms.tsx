"use client";

/**
 * The pages a link in an email lands on.
 *
 * The token is in the URL's fragment, which a browser keeps to itself: it is in
 * no server log and no Referer header. So it can only be read here. Opening the
 * page spends nothing; a button does.
 */
import Link from "next/link";
import { useEffect, useState, useSyncExternalStore } from "react";

import {
  checkRegistrationLinkAction,
  completeRegistrationAction,
  confirmVerificationAction,
  type LinkState,
} from "@/app/actions/auth";
import { AuthForm, PasswordField, type AuthFormCopy } from "@/components/auth/AuthForm";
import { Card, CardBody } from "@/components/ui/Card";
import { Field, TextInput } from "@/components/ui/Field";
import { Callout } from "@/components/ui/States";
import type { Locale } from "@/i18n/config";
import { localePath } from "@/i18n/routing";

function subscribe(onChange: () => void) {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

/** null until the browser has it; "" when the link carries none. */
function useLinkToken(): string | null {
  return useSyncExternalStore(
    subscribe,
    () => new URLSearchParams(window.location.hash.slice(1)).get("token") ?? "",
    () => null,
  );
}

type CompleteText = Record<
  | "submit"
  | "checking"
  | "startAgain"
  | "expiredTitle"
  | "expiredBody"
  | "usedTitle"
  | "usedBody"
  | "invalidTitle"
  | "invalidBody"
  | "unknownTitle"
  | "unknownBody",
  string
>;

type RegisterFields = Record<
  "displayName" | "displayNameHint" | "passwordHint" | "confirmPassword",
  string
>;

export function CompleteRegistration({
  locale,
  copy,
  text,
  fields,
}: {
  locale: Locale;
  copy: AuthFormCopy;
  text: CompleteText;
  fields: RegisterFields;
}) {
  const token = useLinkToken();
  const [checked, setChecked] = useState<{ token: string; state: LinkState } | null>(null);

  useEffect(() => {
    if (!token) return;
    let current = true;
    checkRegistrationLinkAction(token).then((state) => {
      if (current) setChecked({ token, state });
    });
    return () => {
      current = false;
    };
  }, [token]);

  const state: LinkState | null =
    token === "" ? "invalid" : checked && checked.token === token ? checked.state : null;

  if (!state) {
    return (
      <p role="status" className="text-center text-sm text-muted">
        {text.checking}
      </p>
    );
  }
  if (state !== "valid") {
    return (
      <Callout tone="warning" title={text[`${state}Title`]}>
        {text[`${state}Body`]}{" "}
        <Link href={localePath(locale, "/register")} className="font-medium text-accent hover:underline">
          {text.startAgain}
        </Link>
      </Callout>
    );
  }

  return (
    <Card>
      <CardBody>
        <AuthForm action={completeRegistrationAction} submitLabel={text.submit} copy={copy}>
          <input type="hidden" name="token" value={token ?? ""} />
          <input type="hidden" name="locale" value={locale} />
          <Field label={fields.displayName} htmlFor="display_name" hint={fields.displayNameHint}>
            <TextInput
              id="display_name"
              name="display_name"
              type="text"
              maxLength={120}
              autoComplete="name"
            />
          </Field>
          <PasswordField
            label={copy.password}
            autoComplete="new-password"
            minLength={10}
            hint={fields.passwordHint}
          />
          <PasswordField
            name="confirm_password"
            label={fields.confirmPassword}
            autoComplete="new-password"
            minLength={10}
          />
        </AuthForm>
      </CardBody>
    </Card>
  );
}

export function ConfirmEmail({
  locale,
  copy,
  text,
}: {
  locale: Locale;
  copy: AuthFormCopy;
  text: Record<"submit" | "noTokenTitle" | "noTokenBody" | "account", string>;
}) {
  const token = useLinkToken();
  if (token === null) return null;
  if (!token) {
    return (
      <Callout tone="warning" title={text.noTokenTitle}>
        {text.noTokenBody}{" "}
        <Link href={localePath(locale, "/account")} className="font-medium text-accent hover:underline">
          {text.account}
        </Link>
      </Callout>
    );
  }
  return (
    <Card>
      <CardBody>
        <AuthForm action={confirmVerificationAction} submitLabel={text.submit} copy={copy}>
          <input type="hidden" name="token" value={token} />
          <input type="hidden" name="locale" value={locale} />
        </AuthForm>
      </CardBody>
    </Card>
  );
}
