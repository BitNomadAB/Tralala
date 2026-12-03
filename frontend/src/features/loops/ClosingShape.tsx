import { SkeletonCard, SkeletonLine } from "@/components/ui/placeholder";

/** One decision's shapes: what it warns about, its fields and its button at the right. */
function DecisionShape() {
  return (
    <>
      <SkeletonCard />
      <SkeletonLine className="h-9" />
      <SkeletonLine className="h-9" />
      <SkeletonLine className="ml-auto h-9 w-48" />
    </>
  );
}

/**
 * The shapes a dialog that closes a Loop shows while what it decides on loads: the acceptance and,
 * where the Loop is in QA, the QA decision under it.
 */
export function ClosingShape({ withQa = false }: { withQa?: boolean | undefined }) {
  return (
    <>
      <DecisionShape />
      {withQa ? <DecisionShape /> : null}
    </>
  );
}
