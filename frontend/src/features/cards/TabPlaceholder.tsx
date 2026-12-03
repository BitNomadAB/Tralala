import type { ReactNode } from "react";
import { Placeholder, QuietPlaceholder } from "@/components/ui/placeholder";

/**
 * The place of a tab's content that has not come. Every tab panel is drawn, the hidden ones too, so
 * a hidden panel's placeholder is silent: the Ticket's own placeholder already said what loads. The
 * tab a person shows says "Loading {what}…" once, when it is chosen while its content is still on
 * its way.
 */
export function TabPlaceholder({
  shown,
  what,
  children,
}: {
  /** The tab's panel is the one on screen. */
  shown: boolean;
  what: string;
  children: ReactNode;
}) {
  if (shown) return <Placeholder what={what}>{children}</Placeholder>;
  return <QuietPlaceholder>{children}</QuietPlaceholder>;
}
