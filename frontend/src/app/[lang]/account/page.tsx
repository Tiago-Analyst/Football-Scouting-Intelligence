import type { Metadata } from "next";
import { redirect } from "next/navigation";

import {
  changePasswordAction,
  deleteAccountAction,
  requestVerificationAction,
  signOutEverywhereAction,
} from "@/app/actions/auth";
import { AuthForm, PasswordField } from "@/components/auth/AuthForm";
import { PageHeader } from "@/components/shell/PageHeader";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Callout } from "@/components/ui/States";
import { getDictionary, getLocale } from "@/i18n/dictionaries";
import { formatters } from "@/i18n/format";
import { localePath } from "@/i18n/routing";
import { getCurrentUser } from "@/lib/auth";
import { NOINDEX } from "@/lib/metadata";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getDictionary();
  return { robots: NOINDEX, title: t.auth.account.metaTitle, description: t.auth.account.metaDescription };
}

export default async function AccountPage({
  searchParams,
}: {
  searchParams: Promise<{ verified?: string; verification?: string }>;
}) {
  const t = await getDictionary();
  const f = await formatters();
  const a = t.auth.account;
  const copy = { ...t.auth.form, errors: t.auth.errors };
  const user = await getCurrentUser();
  const locale = await getLocale();
  if (!user) redirect(localePath(locale, "/sign-in?next=/account"));
  const { verified, verification } = await searchParams;

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow={a.eyebrow}
        title={user.display_name ?? user.email}
        description={a.description}
      />

      {verified && user.email_verified ? (
        <Callout tone="note" title={a.verifiedNotice}>
          {a.verifiedBody}
        </Callout>
      ) : null}
      {verification === "sent" && !user.email_verified ? (
        <Callout tone="note" title={a.sentTitle}>
          {a.sentNotice}
        </Callout>
      ) : null}
      {verification === "required" && !user.email_verified ? (
        <Callout tone="warning" title={a.requiredTitle}>
          {a.requiredNotice}
        </Callout>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title={a.detailsTitle} />
          <CardBody>
            {/* Label above value on a phone: beside the label the value column was
                ~155px and a long address broke mid-word ("…gmail." / "com"). */}
            <dl className="grid grid-cols-1 gap-x-6 gap-y-1 text-sm sm:grid-cols-[auto_1fr] sm:gap-y-3 [&>dd]:mb-2 sm:[&>dd]:mb-0">
              <dt className="text-muted">{a.email}</dt>
              {/* Wraps: truncated, a phone showed only part of the address. */}
              <dd className="min-w-0 break-all">{user.email}</dd>
              <dt className="text-muted">{a.verification}</dt>
              <dd>{user.email_verified ? a.verified : a.unverified}</dd>
              <dt className="text-muted">{a.displayName}</dt>
              <dd>
                {user.display_name ?? <span className="text-subtle">{a.displayNameUnset}</span>}
              </dd>
              <dt className="text-muted">{a.created}</dt>
              <dd className="tabular">{f.dateTime(user.created_at)}</dd>
              <dt className="text-muted">{a.lastSignIn}</dt>
              <dd className="tabular">
                {user.last_login_at ? (
                  f.dateTime(user.last_login_at)
                ) : (
                  <span className="text-subtle">{a.firstSignIn}</span>
                )}
              </dd>
            </dl>
            {user.email_verified ? null : (
              <div className="mt-4 space-y-3 border-t border-border pt-4">
                <p className="text-sm text-muted">{a.verifyBody}</p>
                <AuthForm action={requestVerificationAction} submitLabel={a.verifySubmit} copy={copy}>
                  <input type="hidden" name="locale" value={locale} />
                </AuthForm>
              </div>
            )}
          </CardBody>
        </Card>

        <Card>
          <CardHeader title={a.changeTitle} description={a.changeDescription} />
          <CardBody>
            <AuthForm action={changePasswordAction} submitLabel={a.changeSubmit} copy={copy}>
              <PasswordField
                name="current_password"
                label={a.currentPassword}
                autoComplete="current-password"
              />
              <PasswordField
                name="new_password"
                label={a.newPassword}
                autoComplete="new-password"
                minLength={10}
                hint={a.newPasswordHint}
              />
              <PasswordField
                name="confirm_password"
                label={a.confirmNewPassword}
                autoComplete="new-password"
                minLength={10}
              />
            </AuthForm>
          </CardBody>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader title={a.sessionsTitle} description={a.sessionsDescription} />
          <CardBody className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <p className="max-w-xl text-sm text-muted">{a.sessionsBody}</p>
            <form action={signOutEverywhereAction} className="shrink-0">
              <Button type="submit" variant="danger">
                {a.signOutEverywhere}
              </Button>
            </form>
          </CardBody>
        </Card>

        {/* Last, and apart from the harmless controls above: this one cannot be
            undone. The password is the confirmation, as the backend requires. */}
        <Card className="lg:col-span-2 border-danger/40">
          <CardHeader title={a.deleteTitle} description={a.deleteDescription} />
          <CardBody className="grid gap-6 lg:grid-cols-2">
            <p className="max-w-xl text-sm text-muted">{a.deleteBody}</p>
            <AuthForm
              action={deleteAccountAction}
              submitLabel={a.deleteSubmit}
              copy={copy}
              destructive
            >
              <PasswordField
                name="password"
                label={a.deletePassword}
                autoComplete="current-password"
              />
            </AuthForm>
          </CardBody>
        </Card>
      </div>
    </div>
  );
}
