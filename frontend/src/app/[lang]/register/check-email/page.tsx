import type { Metadata } from "next";

import { AppLink as Link } from "@/components/ui/AppLink";
import { Card, CardBody, CardFooter } from "@/components/ui/Card";
import { getDictionary } from "@/i18n/dictionaries";
import { NOINDEX } from "@/lib/metadata";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getDictionary();
  return { robots: NOINDEX, title: t.auth.checkEmail.metaTitle };
}

/** The same page whatever the address, which is the point of it. */
export default async function CheckEmailPage() {
  const t = await getDictionary();
  const c = t.auth.checkEmail;
  return (
    <div className="mx-auto w-full max-w-md space-y-6">
      <h1 className="text-center text-2xl font-semibold tracking-tight">{c.title}</h1>
      <Card>
        <CardBody className="space-y-3 text-sm">
          <p>{c.body}</p>
          <p className="text-muted">{c.spam}</p>
          <p>
            <Link href="/register" className="font-medium text-accent hover:underline">
              {c.again}
            </Link>
          </p>
        </CardBody>
        <CardFooter className="text-center">
          <Link href="/sign-in" className="font-medium text-accent hover:underline">
            {c.back}
          </Link>
        </CardFooter>
      </Card>
    </div>
  );
}
