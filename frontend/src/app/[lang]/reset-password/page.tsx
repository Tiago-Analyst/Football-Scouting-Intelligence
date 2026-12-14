import type { Metadata } from "next";

import { ResetPassword } from "@/components/auth/EmailLinkForms";
import { getDictionary, getLocale } from "@/i18n/dictionaries";
import { NOINDEX } from "@/lib/metadata";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getDictionary();
  return { robots: NOINDEX, title: t.auth.reset.metaTitle };
}

export default async function ResetPasswordPage() {
  const t = await getDictionary();
  const r = t.auth.reset;
  return (
    <div className="mx-auto w-full max-w-md space-y-6">
      <div className="space-y-1.5 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">{r.title}</h1>
        <p className="text-sm text-muted">{r.description}</p>
      </div>
      <ResetPassword
        locale={await getLocale()}
        copy={{ ...t.auth.form, errors: t.auth.errors }}
        text={r}
      />
      <noscript>
        <p className="text-center text-sm text-muted">{r.noscript}</p>
      </noscript>
    </div>
  );
}
