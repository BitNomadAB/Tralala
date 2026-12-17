import { useMutation } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { HeldButton } from "@/components/ui/held-button";
import { Field, Input } from "@/components/ui/input";
import { SkeletonLine, WhenAnswered } from "@/components/ui/placeholder";
import { useFieldErrors } from "@/components/ui/useFieldErrors";
import { useToast } from "@/components/ui/useToast";
import { DECIDE_SCOPE } from "@/lib/agentAccess";
import { api, ApiError } from "@/lib/api";
import { apiErrorDescription, describeError } from "@/lib/describeError";
import { fieldProblems, problemAt, type FieldProblem } from "@/lib/fieldProblems";
import { useApiMeta } from "@/lib/queries";
import type { Credential } from "@/lib/types";
import { accessDefaults, type AccessDefaults } from "./accessDefaults";
import { ScopePicker } from "./ScopePicker";

/** The first scope checkbox: where focus goes when the scopes are what is wrong. */
const SCOPES_ID = "credential-scopes";
const DECIDE_ID = "credential-decide";

/** The request fields of a new access, by the control that sends them, in the order they show. */
const ACCESS_CONTROLS = {
  name: "credential-name",
  scopes: SCOPES_ID,
  expires_in_days: "credential-expiry",
};

/** Where a refused access belongs: a scope the role may not grant, a missing expiry, a named field. */
function refusalProblems(error: unknown): FieldProblem[] {
  const named = fieldProblems(error, ACCESS_CONTROLS);
  if (named.length > 0 || !(error instanceof ApiError)) return named;
  if (error.code === "forbidden_scope") return [{ id: SCOPES_ID, message: error.message }];
  if (error.code === "editor_decisions_off" || error.code === "decide_needs_access") {
    return [{ id: DECIDE_ID, message: error.message }];
  }
  if (error.code === "expiry_required") {
    return [{ id: "credential-expiry", message: error.message }];
  }
  return [];
}

interface NewAccessProps {
  isAdmin: boolean;
  /** The created access, with its token shown once. */
  onIssued: (credential: Credential) => void;
}

/** The form's outline while /meta has not answered: a name, a few scopes, the expiry. */
const FORM_SHAPE = (
  <>
    <SkeletonLine className="h-9" />
    <SkeletonLine className="w-1/3" />
    <SkeletonLine className="w-1/2" />
    <SkeletonLine className="w-1/2" />
    <SkeletonLine className="h-9" />
  </>
);

/**
 * The form inside the dialog. It mounts each time the dialog opens, and only once /meta has
 * answered, so it takes the installation's defaults (lifetime, scopes) when it starts, never a
 * fallback in their place.
 */
function NewAccessForm({
  isAdmin,
  scopeChoices,
  offerDecide,
  defaultExpiry,
  expiryHint,
  onIssued,
  onCancel,
}: NewAccessProps & AccessDefaults & { onCancel: () => void }) {
  const toast = useToast();
  const [name, setName] = useState("");
  const [choices] = useState(() => (offerDecide ? [...scopeChoices, DECIDE_SCOPE] : scopeChoices));
  const [scopes, setScopes] = useState(choices);
  const [confirmed, setConfirmed] = useState(false);
  const [expires, setExpires] = useState(defaultExpiry);
  const needsConfirmation = scopes.includes(DECIDE_SCOPE) && !confirmed;
  const fields = useFieldErrors();
  const scopesError = fields.errorOf(SCOPES_ID);
  const decideError = fields.errorOf(DECIDE_ID);

  const createMutation = useMutation({
    mutationFn: () =>
      api.createCredential({
        name: name.trim(),
        scopes,
        expires_in_days: expires.trim() === "" ? undefined : Number(expires),
      }),
    onSuccess: onIssued,
    onError: (error) => {
      if (fields.report(refusalProblems(error))) return;
      toast.push({
        title: "Could not create the agent access",
        description: apiErrorDescription(error),
        variant: "error",
      });
    },
  });

  return (
    <form
      className="flex flex-col gap-3"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        const problems = [
          ...problemAt("credential-name", name.trim() ? null : "Name the agent access."),
          ...problemAt(
            SCOPES_ID,
            scopes.some((scope) => scope !== DECIDE_SCOPE) ? null : "Choose at least one scope.",
          ),
        ];
        if (!fields.report(problems) && !needsConfirmation && !createMutation.isPending)
          createMutation.mutate();
      }}
    >
      <Field
        label="Agent name"
        htmlFor="credential-name"
        hint="Name it after the machine that will hold the key."
        error={fields.errorOf("credential-name")}
      >
        <Input
          id="credential-name"
          value={name}
          onChange={(event) => {
            setName(event.target.value);
            fields.set("credential-name", null);
          }}
          required
          maxLength={200}
        />
      </Field>
      <ScopePicker
        choices={choices}
        selected={scopes}
        confirm
        confirmed={confirmed}
        onConfirm={setConfirmed}
        scopesError={scopesError}
        decideError={decideError}
        onChange={(next) => {
          fields.set(SCOPES_ID, null);
          fields.set(DECIDE_ID, null);
          if (!next.includes(DECIDE_SCOPE)) setConfirmed(false);
          setScopes(next);
        }}
      />
      <Field
        label="Expires in days"
        htmlFor="credential-expiry"
        hint={expiryHint}
        error={fields.errorOf("credential-expiry")}
      >
        <Input
          id="credential-expiry"
          type="number"
          min={isAdmin ? 0 : 1}
          max={3650}
          value={expires}
          onChange={(event) => {
            setExpires(event.target.value);
            fields.set("credential-expiry", null);
          }}
        />
      </Field>
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <HeldButton type="submit" held={createMutation.isPending} disabled={needsConfirmation}>
          <ShieldCheck size={14} /> Create access
        </HeldButton>
      </div>
    </form>
  );
}

/**
 * A person issues a key for an interaction agent on their own machine. Opened before /meta has
 * answered, the dialog draws the form's outline until it has; a failed /meta can be retried before choosing permissions.
 */
export function NewAccessDialog({
  open,
  onOpenChange,
  isAdmin,
  onIssued,
}: NewAccessProps & { open: boolean; onOpenChange: (open: boolean) => void }) {
  const metaQuery = useApiMeta();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="New interaction agent access"
        description="All available permissions start selected. Clear any the agent does not need."
      >
        <WhenAnswered queries={[metaQuery]} what="the rights you can give" shape={FORM_SHAPE}>
          {() => (
            <>
              {!metaQuery.data ? (
                <>
                  <p role="alert" className="mb-3 text-xs text-[var(--destructive)]">
                    {describeError(metaQuery.error, "The rights you can give could not be read.")}
                  </p>
                  <Button onClick={() => void metaQuery.refetch()}>Try again</Button>
                </>
              ) : (
                <NewAccessForm
                  isAdmin={isAdmin}
                  {...accessDefaults(isAdmin, metaQuery.data)}
                  onIssued={onIssued}
                  onCancel={() => onOpenChange(false)}
                />
              )}
            </>
          )}
        </WhenAnswered>
      </DialogContent>
    </Dialog>
  );
}
