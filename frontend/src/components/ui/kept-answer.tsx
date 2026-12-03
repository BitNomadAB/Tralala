import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/**
 * The previous answer of a search or a filter, kept on screen while the new one is on its way, so
 * the list is not emptied on every key the person types. While `stale` it is dimmed, busy and
 * inert: it reads as not the answer yet, and nothing in it can be pressed or focused as if it were.
 */
export function KeptAnswer({
  stale,
  children,
  className,
}: {
  stale: boolean;
  children: ReactNode;
  className?: string | undefined;
}) {
  return (
    <div
      aria-busy={stale ? true : undefined}
      inert={stale}
      data-stale={stale ? "" : undefined}
      className={cn(
        "transition-opacity motion-reduce:transition-none",
        stale && "opacity-60",
        className,
      )}
    >
      {children}
    </div>
  );
}
