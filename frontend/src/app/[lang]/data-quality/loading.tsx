import { CardSkeleton, Skeleton } from "@/components/ui/Skeleton";
import { getDictionary } from "@/i18n/dictionaries";

/**
 * Loading state for this route.
 *
 * Deliberately per-segment rather than one at the root.
 *
 * A loading boundary starts the response body streaming, and once the body is
 * streaming the status code has already been sent: `notFound()` below it can
 * only render not-found UI with a 200. One boundary at the root therefore made
 * every missing player a soft 404 - `/players/999999999` returned the right
 * page under the wrong status, which is what analytics and compliance read.
 *
 * So the boundary lives on the segments that are slow enough to need it, and
 * the routes that can legitimately not exist - a player id, a shortlist id -
 * have none above them and answer 404 properly.
 *
 * It reserves the height of the screen. The report that replaces it is far
 * taller than this skeleton, so a short skeleton left the footer sitting inside
 * the viewport and the report then pushed it out: a layout shift of 0.31 on
 * desktop and 0.44 on mobile whenever the data arrived after the first paint,
 * which is every visit on a slow connection. With the footer already below the
 * fold, nothing visible moves. Reserving space, not hiding or faking content.
 */
export default async function Loading() {
  const t = await getDictionary();
  return (
    <div className="min-h-svh space-y-8" role="status" aria-label={t.common.states.loadingPage}>
      <div className="space-y-2.5">
        <Skeleton className="h-3 w-24" />
        <Skeleton className="h-8 w-72" />
        <Skeleton className="h-3.5 w-full max-w-xl" />
      </div>
      <CardSkeleton label={t.common.states.loading} lines={4} />
    </div>
  );
}
