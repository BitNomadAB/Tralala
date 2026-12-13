import { Button } from "@/components/ui/button";
import { FieldMessage } from "@/components/ui/input";
import { DECIDE_LABEL, DECIDE_SCOPE, DECIDE_WARNING } from "@/lib/agentAccess";

export function ScopePicker({
  choices,
  selected,
  onChange,
  scopesError,
  decideError,
  confirm,
  confirmed,
  onConfirm,
}: {
  choices: string[];
  selected: string[];
  onChange: (selection: string[]) => void;
  scopesError?: string | undefined;
  decideError?: string | undefined;
  confirm: boolean;
  confirmed: boolean;
  onConfirm: (value: boolean) => void;
}) {
  const locked = selected.filter((item) => !choices.includes(item));
  const all = choices.every((item) => selected.includes(item));
  const visible = [...choices, ...locked];
  const ordinary = visible.filter((item) => item !== DECIDE_SCOPE);
  const deciding = selected.includes(DECIDE_SCOPE);

  function toggle(item: string) {
    onChange(selected.includes(item) ? selected.filter((s) => s !== item) : [...selected, item]);
  }
  return (
    <>
      <fieldset
        className="flex flex-col gap-2"
        aria-describedby={scopesError ? "credential-scopes-error" : undefined}
      >
        <legend className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
          Scopes
        </legend>
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs text-[var(--muted-foreground)]" aria-live="polite">
            {selected.length - locked.length} of {choices.length} selectable permissions
          </span>
          <Button
            size="sm"
            variant="outline"
            disabled={!choices.length}
            onClick={() => onChange(all ? locked : [...choices, ...locked])}
          >
            {all ? "Deselect all" : "Select all"}
          </Button>
        </div>
        <div className="grid gap-2 sm:grid-cols-2">
          {ordinary.map((scope, index) => (
            <label key={scope} className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                id={index === 0 ? "credential-scopes" : undefined}
                disabled={locked.includes(scope)}
                checked={selected.includes(scope)}
                onChange={() => toggle(scope)}
              />
              {scope}
            </label>
          ))}
        </div>
        {scopesError ? (
          <FieldMessage id="credential-scopes-error">{scopesError}</FieldMessage>
        ) : null}
        {visible.includes(DECIDE_SCOPE) ? (
          <div className="grid gap-1 rounded-lg border border-[var(--border)] p-3">
            <label className="flex items-center gap-2 text-sm font-medium">
              <input
                type="checkbox"
                id="credential-decide"
                checked={deciding}
                disabled={locked.includes(DECIDE_SCOPE)}
                onChange={() => toggle(DECIDE_SCOPE)}
                aria-describedby={
                  decideError
                    ? "credential-decide-error credential-decide-warning"
                    : "credential-decide-warning"
                }
                aria-invalid={decideError ? true : undefined}
              />
              {DECIDE_LABEL}
            </label>
            {decideError ? (
              <FieldMessage id="credential-decide-error">{decideError}</FieldMessage>
            ) : null}
            <p id="credential-decide-warning" className="text-xs">
              {DECIDE_WARNING}
            </p>
          </div>
        ) : null}
        {locked.length ? (
          <p className="text-xs">
            Locked permissions stay unchanged. Only the owner can grant decision rights when the
            installation allows it.
          </p>
        ) : null}
        {selected.includes("boards:admin") ? (
          <p className="text-xs text-[var(--warning)]">
            Board administration includes deleting boards and restoring backups.
          </p>
        ) : null}
      </fieldset>
      {confirm && deciding ? (
        <label className="flex items-center gap-2 text-sm font-medium">
          <input
            type="checkbox"
            checked={confirmed}
            onChange={(event) => onConfirm(event.target.checked)}
          />
          I allow this key to make decisions in my name
        </label>
      ) : null}
    </>
  );
}
