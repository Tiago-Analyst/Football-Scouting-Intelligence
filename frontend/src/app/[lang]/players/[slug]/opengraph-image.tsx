/** A player's card: the name, and that it is a profile. Nothing measured. */
import { notFound } from "next/navigation";

import { OG_SIZE, ogCopy, shareCard } from "@/lib/og";
import { getPlayerProfile } from "@/lib/players";

export const alt = ogCopy("en").common.productName;
export const size = OG_SIZE;
export const contentType = "image/png";

export const revalidate = 86400;

/**
 * None at build time. A card is drawn the first time somebody shares that
 * player and kept, so thousands of profiles cost the deploy nothing.
 */
export function generateStaticParams() {
  return [];
}

export default async function Image({
  params,
}: {
  params: Promise<{ lang: string; slug: string }>;
}) {
  const { lang, slug } = await params;
  const profile = await getPlayerProfile(slug);
  if (!profile) notFound();

  const { common, profile: copy } = ogCopy(lang);
  return shareCard({
    product: common.productName,
    eyebrow: copy.eyebrow,
    title: profile.player.name,
    footer: common.descriptor,
  });
}
