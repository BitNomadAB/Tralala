import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { HeldButton } from "@/components/ui/held-button";
import { Placeholder, SkeletonLine } from "@/components/ui/placeholder";
import { useToast } from "@/components/ui/useToast";
import { DECIDE_SCOPE } from "@/lib/agentAccess";
import { api, ApiError } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import { keys as queryKeys, useCredentials } from "@/lib/queries";
import type { Credential } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";
import { credentialState } from "./credentialState";
import { ScopePicker } from "./ScopePicker";

interface EditProps {
  credential: Credential;
  onClose: () => void;
  onUpdated: () => void;
  onReload: (credential: Credential) => void;
}

function PermissionHistory({ id, version }: { id: string; version: number }) {
  const history = useQuery({
    queryKey: queryKeys.credentialHistory(id, version),
    queryFn: () => api.scopeHistory(id),
  });
  return (
    <section className="grid gap-2 border-t border-[var(--border)] pt-3 text-xs">
      <h3 className="font-medium">Permission history</h3>
      {history.isPending ? (
        <Placeholder what="permission history">
          <SkeletonLine />
        </Placeholder>
      ) : null}
      {history.isError ? <p role="alert">{describeError(history.error)}</p> : null}
      {history.data?.map((change) => (
        <div key={change.scope_version}>
          <p>
            {change.actor_name} · {formatDateTime(change.changed_at)}
          </p>
          {change.added.length ? <p>Added {change.added.join(", ")}</p> : null}
          {change.removed.length ? <p>Removed {change.removed.join(", ")}</p> : null}
        </div>
      ))}
    </section>
  );
}

export function EditPermissionsDialog(props: EditProps) {
  const { credential, onClose } = props;
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent
        title={`Permissions for ${credential.name}`}
        description={
          credential.owner_name
            ? `Owner · ${credential.owner_name}`
            : "Installation-wide key. You can only remove permissions."
        }
      >
        <Permissions key={credential.scope_version} {...props} />
      </DialogContent>
    </Dialog>
  );
}

function Permissions({ credential, onClose, onUpdated, onReload }: EditProps) {
  const toast = useToast();
  const keys = useCredentials("all");
  const [selected, setSelected] = useState(credential.scopes);
  const [confirmed, setConfirmed] = useState(false);
  const choices = credential.editable_scopes ?? [];
  const version = credential.scope_version;
  const editable =
    credentialState(credential) === "active" && choices.length > 0 && version !== undefined;
  const added = selected.filter((item) => !credential.scopes.includes(item));
  const removed = credential.scopes.filter((item) => !selected.includes(item));
  const valid = selected.some((item) => item !== DECIDE_SCOPE);
  const confirm = added.includes(DECIDE_SCOPE);
  const save = useMutation({
    mutationFn: (revision: number) => api.changeScopes(credential.id, revision, selected),
    onSuccess: () => {
      onUpdated();
      onClose();
      toast.push({
        title: "Permissions saved",
        description: "The same key uses these permissions on its next request.",
        variant: "success",
      });
    },
    onError: () => {
      onUpdated();
    },
  });
  const conflict = save.error instanceof ApiError && save.error.code === "version_conflict";
  const updated = keys.data?.find((key) => key.id === credential.id);
  return (
    <div className="grid gap-4">
      {editable ? (
        <>
          <ScopePicker
            choices={choices}
            selected={selected}
            confirm={confirm}
            confirmed={confirmed}
            onConfirm={setConfirmed}
            onChange={(next) => {
              if (!next.includes(DECIDE_SCOPE)) setConfirmed(false);
              setSelected(next);
            }}
            scopesError={
              valid ? undefined : "Choose at least one scope besides the right to decide."
            }
          />
          <div
            className="grid gap-1 rounded-lg bg-[var(--surface-raised)] p-3 text-sm"
            aria-live="polite"
          >
            <p className="font-medium">Review changes</p>
            <p>Add · {added.join(", ") || "None"}</p>
            <p>Remove · {removed.join(", ") || "None"}</p>
            <p className="text-xs">Changes apply on the next request. The key stays the same.</p>
          </div>
          {conflict ? (
            <div role="alert" className="grid gap-2">
              <p>
                Someone changed these permissions. Reload the saved choices before editing again.
              </p>
              <Button
                variant="outline"
                disabled={keys.isFetching}
                onClick={() => {
                  if (updated && updated.scope_version !== version) onReload(updated);
                  else
                    void keys.refetch().then(({ data }) => {
                      const current = data?.find((key) => key.id === credential.id);
                      if (current) onReload(current);
                    });
                }}
              >
                Reload saved permissions
              </Button>
            </div>
          ) : save.error ? (
            <p role="alert">{describeError(save.error)}</p>
          ) : null}
        </>
      ) : (
        <p className="text-sm">This key cannot be edited.</p>
      )}
      {version && version > 1 ? <PermissionHistory id={credential.id} version={version} /> : null}
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onClose}>
          {editable ? "Cancel" : "Close"}
        </Button>
        {editable ? (
          <HeldButton
            held={save.isPending}
            disabled={
              !valid || conflict || (confirm && !confirmed) || added.length + removed.length === 0
            }
            onClick={() => save.mutate(version)}
          >
            Save permissions
          </HeldButton>
        ) : null}
      </div>
    </div>
  );
}
