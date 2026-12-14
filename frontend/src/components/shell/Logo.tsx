import { cn } from "@/lib/cn";

/**
 * Wordmark. The glyph is a sieve (`crivo`): a grid of muted points with one,
 * in the accent colour, that gets through. `app/favicon.ico` draws the same.
 *
 * The name arrives as a prop rather than being read here or written here. It
 * used to be a literal in the JSX below, which made the header a fifth place
 * the product was named - and the fifth place was free to disagree with the
 * other four, which one of them did. See `lib/product.ts`.
 */
export function Logo({ name, className }: { name: string; className?: string }) {
  return (
    <span className={cn("flex items-center gap-2", className)}>
      <svg viewBox="0 0 24 24" aria-hidden className="h-5 w-5 shrink-0" fill="currentColor">
        <g className="text-subtle">
          {[5, 12, 19].flatMap((y) =>
            [5, 12, 19]
              .filter((x) => x !== 12 || y !== 12)
              .map((x) => <circle key={`${x}-${y}`} cx={x} cy={y} r="2" />),
          )}
        </g>
        <circle className="text-accent" cx="12" cy="12" r="3.2" />
      </svg>
      {/*
       * Shown at every width. The longer former name had to stand down between
       * lg and xl or the Portuguese header scrolled sideways;
       * `header-fits.test.mjs` notices if a name or a nav item brings that back.
       */}
      <span className="text-sm font-semibold tracking-wide">{name}</span>
    </span>
  );
}
