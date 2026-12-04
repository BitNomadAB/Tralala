import { Chip } from "@/components/ui/chip";
import { PRIVATE } from "./privateThreadRules";

/**
 * The mark "Private" on a private thread: on its row in every list of threads and in its header.
 * The chip a board tile uses for "Archived", so a mark of the same kind reads the same everywhere.
 */
export function PrivateMark() {
  return <Chip className="shrink-0 py-0 text-xs">{PRIVATE}</Chip>;
}
