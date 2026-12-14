/** The card for every page that has no card of its own. */
import { ENABLED_LOCALES } from "@/i18n/config";
import { OG_SIZE, ogCopy, shareCard } from "@/lib/og";
import { SITE_URL } from "@/lib/site";

export const alt = ogCopy("en").common.productName;
export const size = OG_SIZE;
export const contentType = "image/png";

export function generateStaticParams() {
  return ENABLED_LOCALES.map((lang) => ({ lang }));
}

export default async function Image({ params }: { params: Promise<{ lang: string }> }) {
  const { common } = ogCopy((await params).lang);
  return shareCard({
    product: common.productName,
    eyebrow: common.descriptor,
    title: common.signature,
    footer: new URL(SITE_URL).host,
  });
}
