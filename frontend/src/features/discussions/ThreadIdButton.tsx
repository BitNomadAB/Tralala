import { Copy } from "lucide-react";
import { useToast } from "@/components/ui/useToast";
import { COPY_BY_HAND, copyText } from "@/features/settings/copyText";
import { copyIdLabel, shortId } from "./discussionRowRules";

/**
 * A thread's id in a row: its first characters in a mono face, as a button that copies the whole
 * id and says so in a toast. Where the browser will not copy, the toast holds the whole id to copy
 * by hand. It sits above the row's stretched link (`relative z-10`), so pressing it never opens
 * the thread.
 */
export function ThreadIdButton({ id }: { id: string }) {
  const toast = useToast();

  async function copy() {
    if (await copyText(id)) {
      toast.push({ title: "Thread id copied", description: id, variant: "success" });
      return;
    }
    toast.push({
      title: "The browser did not copy the thread id",
      description: `${id} — ${COPY_BY_HAND}`,
      variant: "error",
    });
  }

  return (
    <button
      type="button"
      title="Copy thread id"
      aria-label={copyIdLabel(id)}
      onClick={() => void copy()}
      className="relative z-10 inline-flex items-center gap-1 rounded px-0.5 font-mono text-[12px] text-[var(--muted-foreground)] hover:text-[var(--foreground)] focus-visible:outline-2 focus-visible:outline-[var(--ring)]"
    >
      {shortId(id)}
      <Copy size={12} aria-hidden="true" />
    </button>
  );
}
