import type { Metadata } from "next";

import { PageHeader } from "@/components/shell/PageHeader";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { getDictionary } from "@/i18n/dictionaries";
import { withProduct } from "@/lib/product";
import { pageMetadata } from "@/lib/metadata";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getDictionary();
  return pageMetadata("/privacy", { title: t.privacy.meta.title, description: t.privacy.meta.description });
}

/**
 * What the site keeps about a person, in plain words.
 *
 * Every claim here is a statement about code that exists, and
 * `privacy-notice.test.mjs` pins the ones that can be pinned (cookie names,
 * lifetimes). A privacy notice that drifts from what the software does is worse
 * than none, so a change to what is stored belongs in the same commit as a
 * change to this copy.
 */
export default async function PrivacyPage() {
  const t = await getDictionary();
  const p = t.privacy;

  return (
    <div className="max-w-3xl space-y-8">
      <PageHeader eyebrow={p.eyebrow} title={p.title} description={p.description} />

      {p.sections.map((section) => (
        <Card key={section.title}>
          <CardHeader title={section.title} />
          <CardBody className="space-y-3 text-sm leading-relaxed text-muted">
            {section.paragraphs.map((paragraph) => (
              <p key={paragraph}>{withProduct(t, paragraph)}</p>
            ))}
          </CardBody>
        </Card>
      ))}

      <p className="text-xs text-subtle">{p.updated}</p>
    </div>
  );
}
