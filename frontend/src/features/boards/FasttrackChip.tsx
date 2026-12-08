import { Chip } from "@/components/ui/chip";

/**
 * The mark of a board running in Fasttrack mode, shown on board tiles, the board page header and
 * the Loop header. Strict boards carry no extra chip so the default layout stays quiet.
 */
export function FasttrackChip() {
  return (
    <Chip className="border-[var(--primary)] bg-[color-mix(in_srgb,var(--primary)_10%,transparent)] font-medium text-[var(--primary)]">
      Fasttrack
    </Chip>
  );
}
