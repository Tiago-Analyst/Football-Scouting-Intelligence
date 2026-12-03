/**
 * A tactical-board motif: half a pitch drawn as lines, a zone grid over it and
 * a short passing sequence in the accent colour.
 *
 * Decoration only, so it is hidden from assistive technology and takes no
 * interaction. It is one small inline SVG - no image request, no script - and
 * it is drawn with theme tokens, so it is quiet in both themes. It exists so
 * the product reads as football recruitment before a word of it is read.
 */
export function PitchMotif({ className }: { className?: string }) {
  const line = { stroke: "var(--border-strong)", strokeWidth: 1, fill: "none" } as const;
  const zone = { stroke: "var(--border)", strokeWidth: 1, strokeDasharray: "2 5", fill: "none" } as const;
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      viewBox="0 0 520 360"
      className={className}
      preserveAspectRatio="xMaxYMid meet"
    >
      <g {...zone}>
        <path d="M130 0V360M260 0V360M390 0V360" />
        <path d="M0 120H520M0 240H520" />
      </g>
      <g {...line}>
        <rect x="1" y="1" width="518" height="358" rx="2" />
        <path d="M260 1V359" />
        <circle cx="260" cy="180" r="52" />
        <rect x="1" y="86" width="86" height="188" />
        <rect x="1" y="140" width="30" height="80" />
        <rect x="433" y="86" width="86" height="188" />
        <rect x="489" y="140" width="30" height="80" />
        <path d="M87 150A52 52 0 0 1 87 210" />
        <path d="M433 150A52 52 0 0 0 433 210" />
      </g>
      <g fill="none" stroke="var(--accent)" strokeWidth="1.5" strokeLinecap="round" opacity="0.85">
        <path d="M118 262L214 196L318 226L410 120" strokeDasharray="1 7" />
      </g>
      <g fill="var(--page)" stroke="var(--accent)" strokeWidth="1.5">
        <circle cx="118" cy="262" r="5" />
        <circle cx="214" cy="196" r="5" />
        <circle cx="318" cy="226" r="5" />
      </g>
      <circle cx="410" cy="120" r="6.5" fill="var(--accent)" />
      <circle cx="410" cy="120" r="14" fill="none" stroke="var(--accent)" strokeOpacity="0.35" />
    </svg>
  );
}
