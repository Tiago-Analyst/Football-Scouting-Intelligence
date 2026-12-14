/**
 * The metadata a public page owns: its address, and its address in the other
 * language.
 *
 * Next merges metadata shallowly, segment by segment, so anything the layout
 * says about "this page" is said by every page below it. The layout used to
 * declare the canonical URL, and every page on the site therefore claimed to
 * be the home page. Each page now names itself.
 *
 * The path carries no query string, on purpose: filters, sorting and paging are
 * views of one page, and canonical points all of them at it.
 */
import type { Metadata } from "next";

import { ENABLED_LOCALES, LOCALE_TAG } from "@/i18n/config";
import { getDictionary, getLocale } from "@/i18n/dictionaries";
import { localePath } from "@/i18n/routing";
import { OG_SIZE } from "@/lib/og";
import { SITE_URL } from "@/lib/site";

/** For personal and account pages, which have no place in a search result. */
export const NOINDEX: Metadata["robots"] = { index: false, follow: false };

export async function pageMetadata(path: string, page: Metadata = {}): Promise<Metadata> {
  const locale = await getLocale();
  const t = await getDictionary();
  const url = (other: (typeof ENABLED_LOCALES)[number]) => `${SITE_URL}${localePath(other, path)}`;

  const languages: Record<string, string> = {};
  for (const other of ENABLED_LOCALES) {
    languages[LOCALE_TAG[other]] = url(other);
  }
  languages["x-default"] = url(ENABLED_LOCALES[0] ?? "en");

  // A page that declares openGraph loses the card its parent segment carries,
  // so it is named here. A player has a card of their own, and naming one would
  // replace it.
  const images = path.startsWith("/players/")
    ? {}
    : {
        images: [
          {
            url: `${SITE_URL}/${locale}/opengraph-image`,
            alt: `${t.common.productName} · ${t.common.descriptor}`,
            ...OG_SIZE,
          },
        ],
      };

  return {
    ...page,
    alternates: { canonical: url(locale), languages },
    // Title and description are left out: Next takes them from the page's own.
    openGraph: {
      type: "website",
      siteName: t.common.productName,
      locale: t.common.meta.ogLocale,
      url: url(locale),
      ...images,
    },
  };
}
