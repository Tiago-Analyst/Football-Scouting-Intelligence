import type { Metadata } from "next";

import { forgotPasswordAction } from "@/app/actions/auth";
import { AuthForm, EmailField } from "@/components/auth/AuthForm";
import { AppLink as Link } from "@/components/ui/AppLink";
import { Card, CardBody, CardFooter } from "@/components/ui/Card";
import { Callout } from "@/components/ui/States";
import { getDictionary, getLocale } from "@/i18n/dictionaries";
import { NOINDEX } from "@/lib/metadata";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getDictionary();
  return { robots: NOINDEX, title: t.auth.forgot.metaTitle };
}

export default async function ForgotPasswordPage({
  searchParams,
}: {
  searchParams: Promise<{ sent?: string }>;
}) {
  const t = await getDictionary();
  const f = t.auth.forgot;
  const copy = { ...t.auth.form, errors: t.auth.errors };
  const { sent } = await searchParams;
  const locale = await getLocale();

  return (
    <div className="mx-auto w-full max-w-md space-y-6">
      <div className="space-y-1.5 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">{f.title}</h1>
        <p className="text-sm text-muted">{f.description}</p>
      </div>

      {/* Said for every address, so it says nothing about any of them. */}
      {sent ? (
        <Callout tone="note" title={f.sentTitle}>
          {f.sentBody}
        </Callout>
      ) : null}

      <Card>
        <CardBody>
          <AuthForm action={forgotPasswordAction} submitLabel={f.submit} copy={copy}>
            <input type="hidden" name="locale" value={locale} />
            <EmailField copy={copy} autoFocus />
          </AuthForm>
        </CardBody>
        <CardFooter className="text-center">
          <Link href="/sign-in" className="font-medium text-accent hover:underline">
            {f.back}
          </Link>
        </CardFooter>
      </Card>
    </div>
  );
}
