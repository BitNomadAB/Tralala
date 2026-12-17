import { useMutation, useQueryClient } from "@tanstack/react-query";
import { KeyRound } from "lucide-react";
import { useId, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Placeholder, SkeletonRows } from "@/components/ui/placeholder";
import { useToast } from "@/components/ui/useToast";
import { scopeChoicesFor } from "@/lib/agentAccess";
import { api } from "@/lib/api";
import { apiErrorDescription, describeError } from "@/lib/describeError";
import { keys, useApiMeta, useCredentials } from "@/lib/queries";
import type { Credential } from "@/lib/types";
import { AgentAccessGuide } from "./AgentAccessGuide";
import { ConfirmDialog, type Confirmation } from "./ConfirmDialog";
import { COPY_BY_HAND, copyText } from "./copyText";
import { CredentialRow } from "./CredentialRow";
import { EditPermissionsDialog } from "./EditPermissionsDialog";
import { IssuedTokenDialog } from "./IssuedTokenDialog";
import { NewAccessDialog } from "./NewAccessDialog";

/** What the two buttons of a key do, said under each list and read as the buttons' description. */
const ROTATE_AND_REVOKE =
  "Rotate issues a new token with the same scopes and revokes the old one at once. Revoke stops a key for good.";

const NEW_ACCESS_ID = "new-access-key";

/** A key the person chose to rotate or revoke, waiting for them to confirm (WCAG 3.3.4). */
interface KeyAction {
  type: "rotate" | "revoke";
  credential: Credential;
}

/** What the confirmation asks and says: neither action can be undone. */
function confirmation({ type, credential }: KeyAction): Confirmation {
  return type === "revoke"
    ? {
        title: `Revoke ${credential.name}?`,
        consequence: "Agents using this key lose access at once. This cannot be undone.",
        confirmLabel: "Revoke key",
      }
    : {
        title: `Rotate ${credential.name}?`,
        consequence:
          "The old token stops working at once, so agents using it lose access until they get the new one. You get the new token once.",
        confirmLabel: "Rotate key",
      };
}

interface InteractionAccessCardProps {
  isAdmin: boolean;
  currentUserId: string;
}

/**
 * A person's own agent access, plus the installation-wide view for an administrator.
 *
 * A token is the identity an agent connects with, so this card is deliberately explicit about what a
 * key can do: the scopes it holds, when it last connected, and when it stops working.
 */
export function InteractionAccessCard({ isAdmin, currentUserId }: InteractionAccessCardProps) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const metaQuery = useApiMeta();
  const credentialsQuery = useCredentials(isAdmin ? "all" : "mine");

  const [editing, setEditing] = useState<Credential | null>(null);
  const [creating, setCreating] = useState(false);
  const [issued, setIssued] = useState<Credential | null>(null);
  const [asking, setAsking] = useState<KeyAction | null>(null);
  // A token issued from the New access key dialog gives focus back to that button on closing,
  // as the dialog that opened it is gone; a rotated one gives it back to the Rotate button.
  const [returnFocusId, setReturnFocusId] = useState<string | null>(null);
  const mineHintId = useId();
  const othersHintId = useId();

  const credentials = credentialsQuery.data ?? [];
  const mine = isAdmin
    ? credentials.filter((entry) => entry.owner_actor_id === currentUserId)
    : credentials;
  const others = isAdmin
    ? credentials.filter((entry) => entry.owner_actor_id !== currentUserId)
    : [];

  function invalidate() {
    void queryClient.invalidateQueries({ queryKey: keys.credentials });
    void queryClient.invalidateQueries({ queryKey: keys.users });
  }

  const revokeMutation = useMutation({
    mutationFn: (credential: Credential) => api.revokeCredential(credential.id),
    onSuccess: () => {
      invalidate();
      toast.push({ title: "Agent access revoked", variant: "success" });
    },
    onError: (error) => {
      toast.push({
        title: "Could not revoke the access",
        description: apiErrorDescription(error),
        variant: "error",
      });
    },
  });

  const rotateMutation = useMutation({
    mutationFn: (credential: Credential) => api.rotateCredential(credential.id),
    onSuccess: (credential) => {
      setReturnFocusId(null);
      setIssued(credential);
      invalidate();
      toast.push({
        title: "Agent access rotated",
        description: "The previous token stopped working.",
      });
    },
    onError: (error) => {
      toast.push({
        title: "Could not rotate the access",
        description: apiErrorDescription(error),
        variant: "error",
      });
    },
  });

  async function copyCommand(command: string) {
    if (await copyText(command)) {
      toast.push({ title: "Command copied", variant: "success" });
      return;
    }
    toast.push({
      title: "The browser did not copy the command",
      description: COPY_BY_HAND,
      variant: "error",
    });
  }

  /** A list of keys, its outline until the keys have come, or what the person reads instead. */
  function renderList(entries: Credential[], showOwner: boolean, what: string, none: string) {
    if (credentialsQuery.isPending) {
      return (
        <Placeholder what={what} className="mt-3">
          <SkeletonRows count={2} />
        </Placeholder>
      );
    }
    return (
      <ul className="mt-3 divide-y divide-[var(--border)]">
        {entries.map((credential) => renderRow(credential, showOwner))}
        {entries.length === 0 ? (
          <li className="py-2.5 text-xs text-[var(--muted-foreground)]">
            {credentialsQuery.isError
              ? describeError(credentialsQuery.error, "The agent access could not be read.")
              : none}
          </li>
        ) : null}
      </ul>
    );
  }

  function renderRow(credential: Credential, showOwner: boolean) {
    return (
      <CredentialRow
        key={credential.id}
        credential={credential}
        showOwner={showOwner}
        rotating={rotateMutation.isPending}
        revoking={revokeMutation.isPending && revokeMutation.variables.id === credential.id}
        hintId={showOwner ? othersHintId : mineHintId}
        onPermissions={isAdmin ? () => setEditing(credential) : undefined}
        onRotate={() => setAsking({ type: "rotate", credential })}
        onRevoke={() => setAsking({ type: "revoke", credential })}
      />
    );
  }

  return (
    <>
      <div className="card-surface p-5">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-sm font-semibold">Interaction agent access</h2>
          <Badge tone="brand">you</Badge>
          <Button
            id={NEW_ACCESS_ID}
            size="sm"
            className="ml-auto"
            onClick={() => setCreating(true)}
          >
            <KeyRound size={14} /> New access key
          </Button>
        </div>
        <p className="mt-1 text-xs text-[var(--muted-foreground)]">
          Review the permissions each agent needs. Anyone with a key can use its permissions. The
          key is shown once. Last used helps you identify the connected machine.
        </p>

        <div className="mt-2">
          <AgentAccessGuide
            token={issued?.token}
            onCopy={(command) => {
              void copyCommand(command);
            }}
          />
        </div>
        {renderList(mine, false, "your agent access", "No agent access yet.")}
        <p id={mineHintId} className="mt-2 text-xs text-[var(--muted-foreground)]">
          {ROTATE_AND_REVOKE}
        </p>
      </div>

      {isAdmin ? (
        <div className="card-surface p-5">
          <h2 className="text-sm font-semibold">All agent access</h2>
          <p className="mt-1 text-xs text-[var(--muted-foreground)]">
            Every key in the installation. Disabling a person under Users also revokes their access
            here.
          </p>
          {renderList(others, true, "every agent access", "No other agent access yet.")}
          <p id={othersHintId} className="mt-2 text-xs text-[var(--muted-foreground)]">
            {ROTATE_AND_REVOKE}
          </p>
          {/* The scopes come with /meta; until then, or without it, the line is left out. */}
          {metaQuery.data ? (
            <p className="mt-3 text-xs text-[var(--muted-foreground)]">
              Yours may hold any grantable scope:{" "}
              <code>{scopeChoicesFor(isAdmin, metaQuery.data).join(", ")}</code>
            </p>
          ) : null}
        </div>
      ) : null}

      <ConfirmDialog
        question={asking ? confirmation(asking) : null}
        onCancel={() => setAsking(null)}
        onConfirm={() => {
          if (!asking) return;
          setAsking(null);
          if (asking.type === "revoke") revokeMutation.mutate(asking.credential);
          else rotateMutation.mutate(asking.credential);
        }}
      />

      {editing && isAdmin ? (
        <EditPermissionsDialog
          credential={editing}
          onClose={() => setEditing(null)}
          onUpdated={invalidate}
          onReload={setEditing}
        />
      ) : null}
      <NewAccessDialog
        open={creating}
        onOpenChange={setCreating}
        isAdmin={isAdmin}
        onIssued={(credential) => {
          setReturnFocusId(NEW_ACCESS_ID);
          setIssued(credential);
          setCreating(false);
          invalidate();
        }}
      />

      <IssuedTokenDialog
        issued={issued}
        returnFocusId={returnFocusId}
        onClose={() => setIssued(null)}
      />
    </>
  );
}
