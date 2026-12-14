/**
 * The card a shared link shows: the sieve, the name, one line.
 *
 * No statistics and no pictures of anyone. A number on a card is read without
 * its comparison group, and there is no licence for a photograph or a crest.
 *
 * The dictionaries are imported directly: an image route is a route handler,
 * which has no root params to read the locale from.
 */
import { ImageResponse } from "next/og";

import { isEnabled } from "@/i18n/config";
import enCommon from "@/i18n/dictionaries/en/common.json";
import enProfile from "@/i18n/dictionaries/en/profile.json";
import ptCommon from "@/i18n/dictionaries/pt/common.json";
import ptProfile from "@/i18n/dictionaries/pt/profile.json";

export const OG_SIZE = { width: 1200, height: 630 };

export function ogCopy(lang: string) {
  return isEnabled(lang) && lang === "pt"
    ? { common: ptCommon, profile: ptProfile }
    : { common: enCommon, profile: enProfile };
}

// The dark theme of globals.css, which an image cannot read.
const COLOUR = { page: "#080b0e", text: "#e8edf3", muted: "#98a3b1", accent: "#2fd39b" };

/** The same drawing as `components/shell/Logo.tsx`. */
function Sieve() {
  return (
    <svg width="72" height="72" viewBox="0 0 24 24">
      {[5, 12, 19].flatMap((y) =>
        [5, 12, 19].map((x) => {
          const centre = x === 12 && y === 12;
          return (
            <circle
              key={`${x}-${y}`}
              cx={x}
              cy={y}
              r={centre ? 3.2 : 2}
              fill={centre ? COLOUR.accent : COLOUR.muted}
            />
          );
        }),
      )}
    </svg>
  );
}

export function shareCard({
  product,
  eyebrow,
  title,
  footer,
}: {
  product: string;
  eyebrow: string;
  title: string;
  footer: string;
}) {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: 80,
          background: COLOUR.page,
          color: COLOUR.text,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 24 }}>
          <Sieve />
          <div style={{ fontSize: 48, letterSpacing: 2 }}>{product}</div>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
          <div style={{ fontSize: 32, color: COLOUR.accent }}>{eyebrow}</div>
          <div style={{ fontSize: title.length > 24 ? 72 : 96, lineHeight: 1.1 }}>{title}</div>
        </div>
        <div style={{ fontSize: 30, color: COLOUR.muted }}>{footer}</div>
      </div>
    ),
    OG_SIZE,
  );
}
