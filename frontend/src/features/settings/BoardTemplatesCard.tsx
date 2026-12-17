import { useMutation, useQueryClient } from "@tanstack/react-query";
import { LayoutTemplate, Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { ButtonLink } from "@/components/ui/button-link";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { HeldButton } from "@/components/ui/held-button";
import { Placeholder, SkeletonRows } from "@/components/ui/placeholder";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { apiErrorDescription, describeError } from "@/lib/describeError";
import { keys, useTemplates } from "@/lib/queries";
import type { BoardTemplate } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";
import { entryControlId, removalFocusTarget, useRemovalFocus } from "./removalFocus";

const HEADING_ID = "settings-board-templates";
const editId = (templateId: string) => entryControlId("template-edit", templateId);

export function BoardTemplatesCard() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const templatesQuery = useTemplates();
  const templates = templatesQuery.data ?? [];
  const [deleting, setDeleting] = useState<BoardTemplate | null>(null);
  const removalFocus = useRemovalFocus();

  const deleteMutation = useMutation({
    mutationFn: (template: BoardTemplate) => api.deleteTemplate(template.id),
    onSuccess: (_result, template) => {
      removalFocus.remember(
        removalFocusTarget(
          templates.map((entry) => entry.id),
          template.id,
          editId,
          HEADING_ID,
        ),
      );
      void queryClient.invalidateQueries({ queryKey: keys.templates });
      setDeleting(null);
      toast.push({ title: "Template deleted", variant: "success" });
    },
    onError: (error) => {
      toast.push({
        title: "Could not delete template",
        description: apiErrorDescription(error),
        variant: "error",
      });
    },
  });

  return (
    <div className="card-surface p-5">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id={HEADING_ID} tabIndex={-1} className="text-sm font-semibold">
          Board templates
        </h2>
        <ButtonLink to="/settings/templates/new" size="sm" className="ml-auto">
          <Plus size={14} /> New template
        </ButtonLink>
      </div>
      <p className="mt-1 text-xs text-[var(--muted-foreground)]">
        Templates are stored in the registry database. Pick one when creating a board to prefill its
        description, lists and labels.
      </p>

      {templatesQuery.isPending ? (
        <Placeholder what="the board templates" className="mt-3">
          <SkeletonRows count={3} />
        </Placeholder>
      ) : (
        <div className="mt-3 max-h-72 overflow-y-auto rounded-lg border border-[var(--border)]">
          {templatesQuery.error ? (
            <p role="alert" className="p-3 text-xs text-[var(--destructive)]">
              {describeError(templatesQuery.error, "The board templates could not be read.")}
            </p>
          ) : templates.length === 0 ? (
            <p className="p-3 text-xs text-[var(--muted-foreground)]">
              No templates yet. Create one here or save a board as a template from its header.
            </p>
          ) : (
            <ul className="divide-y divide-[var(--border)]">
              {templates.map((template) => (
                <li key={template.id} className="flex items-start gap-3 p-3">
                  <div className="min-w-0 flex-1">
                    <p className="flex items-center gap-1.5 text-sm font-medium">
                      <LayoutTemplate
                        size={14}
                        className="shrink-0 text-[var(--muted-foreground)]"
                      />
                      <span className="min-w-0 break-words">{template.name}</span>
                    </p>
                    {template.description ? (
                      <p className="mt-0.5 line-clamp-2 text-xs text-[var(--muted-foreground)]">
                        {template.description}
                      </p>
                    ) : null}
                    <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                      {template.list_count > 0 ? template.lists.join(" · ") : "Default lists"} ·{" "}
                      {template.labels.length} label{template.labels.length === 1 ? "" : "s"} ·
                      updated {formatDateTime(template.updated_at)}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    <ButtonLink
                      id={editId(template.id)}
                      to={`/settings/templates/${template.id}`}
                      size="sm"
                      variant="secondary"
                      aria-label={`Edit ${template.name}`}
                    >
                      <Pencil size={14} /> Edit
                    </ButtonLink>
                    <Button
                      size="icon"
                      variant="ghost"
                      title="Delete template"
                      aria-label={`Delete ${template.name}`}
                      onClick={() => setDeleting(template)}
                    >
                      <Trash2 size={14} />
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <Dialog open={Boolean(deleting)} onOpenChange={(open) => !open && setDeleting(null)}>
        <DialogContent
          title="Delete template"
          description="Boards created from it keep their content. This cannot be undone."
          onCloseAutoFocus={removalFocus.onCloseAutoFocus}
        >
          <p className="text-sm">
            Delete <span className="font-semibold">{deleting?.name}</span>?
          </p>
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setDeleting(null)}>
              Cancel
            </Button>
            <HeldButton
              variant="danger"
              held={deleteMutation.isPending}
              onClick={() => deleting && deleteMutation.mutate(deleting)}
            >
              Delete template
            </HeldButton>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
