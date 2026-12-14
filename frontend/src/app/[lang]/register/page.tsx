import type { Metadata } from "next";
import { AppLink as Link } from "@/components/ui/AppLink";
import { redirect } from "next/navigation";

import { startRegistrationAction } from "@/app/actions/auth";
import { AuthForm, EmailField } from "@/components/auth/AuthForm";
import { Card, CardBody, CardFooter } from "@/components/ui/Card";
import { getDictionary, getLocale } from "@/i18n/dictionaries";
import { localePath } from "@/i18n/routing";
import { Callout } from "@/components/ui/States";
import { getCurrentUser, registrationIsOpen } from "@/lib/auth";
import { NOINDEX } from "@/lib/metadata";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getDictionary();
  return { robots: NOINDEX, title: t.auth.register.metaTitle, description: t.auth.register.metaDescription };
}

export default async function RegisterPage() {
  const t = await getDictionary();
  const copy = { ...t.auth.form, errors: t.auth.errors };
  const locale = await getLocale();
  if (await getCurrentUser()) redirect(localePath(locale, "/account"));

  if (!(await registrationIsOpen())) {
    return (
      <div className="mx-auto w-full max-w-md space-y-6">
        <h1 className="text-center text-2xl font-semibold tracking-tight">
          {t.auth.register.title}
        </h1>
        <Callout tone="note" title={t.auth.register.closedTitle}>
          {t.auth.register.closedBody}
        </Callout>
        <p className="text-center text-sm text-muted">
          {t.auth.register.haveAccount}{" "}
          <Link href="/sign-in" className="font-medium text-accent hover:underline">
            {t.auth.register.signIn}
          </Link>
        </p>
      </div>
    );
  }

  return (
    <div className="mx-auto w-full max-w-md space-y-6">
      <div className="space-y-1.5 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">{t.auth.register.title}</h1>
        <p className="text-sm text-muted">{t.auth.register.description}</p>
      </div>

      <Card>
        <CardBody>
          <AuthForm
            action={startRegistrationAction}
            submitLabel={t.auth.register.submit}
            copy={copy}
          >
            <input type="hidden" name="locale" value={locale} />
            <EmailField copy={copy} autoFocus />
          </AuthForm>
        </CardBody>
        <CardFooter className="text-center text-muted">
          {t.auth.register.haveAccount}{" "}
          <Link href="/sign-in" className="font-medium text-accent hover:underline">
            {t.auth.register.signIn}
          </Link>
        </CardFooter>
      </Card>
    </div>
  );
}
