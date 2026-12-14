import type { Metadata } from "next";

import { ConfirmEmail } from "@/components/auth/EmailLinkForms";
import { AppLink as Link } from "@/components/ui/AppLink";
import { Callout } from "@/components/ui/States";
import { getDictionary, getLocale } from "@/i18n/dictionaries";
import { getCurrentUser } from "@/lib/auth";
import { NOINDEX } from "@/lib/metadata";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getDictionary();
  return { robots: NOINDEX, title: t.auth.verifyEmail.metaTitle };
}

export default async function VerifyEmailPage() {
  const t = await getDictionary();
  const v = t.auth.verifyEmail;
  const user = await getCurrentUser();

  return (
    <div className="mx-auto w-full max-w-md space-y-6">
      <div className="space-y-1.5 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">{v.title}</h1>
        <p className="text-sm text-muted">{v.description}</p>
      </div>
      {/* Signing in first is what makes the link not enough on its own. */}
      {!user ? (
        <Callout tone="note" title={v.signInTitle}>
          {v.signInBody}{" "}
          <Link href="/sign-in?next=/account" className="font-medium text-accent hover:underline">
            {v.signIn}
          </Link>
        </Callout>
      ) : user.email_verified ? (
        <Callout tone="note" title={t.auth.account.verifiedNotice}>
          <Link href="/account" className="font-medium text-accent hover:underline">
            {v.account}
          </Link>
        </Callout>
      ) : (
        <ConfirmEmail
          locale={await getLocale()}
          copy={{ ...t.auth.form, errors: t.auth.errors }}
          text={v}
        />
      )}
    </div>
  );
}
