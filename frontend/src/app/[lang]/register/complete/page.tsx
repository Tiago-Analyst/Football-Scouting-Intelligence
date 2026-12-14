import type { Metadata } from "next";

import { CompleteRegistration } from "@/components/auth/EmailLinkForms";
import { getDictionary, getLocale } from "@/i18n/dictionaries";
import { NOINDEX } from "@/lib/metadata";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getDictionary();
  return { robots: NOINDEX, title: t.auth.complete.metaTitle };
}

export default async function CompleteRegistrationPage() {
  const t = await getDictionary();
  const c = t.auth.complete;
  return (
    <div className="mx-auto w-full max-w-md space-y-6">
      <div className="space-y-1.5 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">{c.title}</h1>
        <p className="text-sm text-muted">{c.description}</p>
      </div>
      <CompleteRegistration
        locale={await getLocale()}
        copy={{ ...t.auth.form, errors: t.auth.errors }}
        text={c}
        fields={t.auth.register}
      />
      <noscript>
        <p className="text-center text-sm text-muted">{c.noscript}</p>
      </noscript>
    </div>
  );
}
