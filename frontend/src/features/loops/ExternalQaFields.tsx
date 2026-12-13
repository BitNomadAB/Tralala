import { Field, Input, Textarea } from "@/components/ui/input";

export function ExternalQaFields({
  scope,
  results,
  setScope,
  setResults,
  disabled,
  hint,
}: {
  scope: string;
  results: string;
  setScope: (value: string) => void;
  setResults: (value: string) => void;
  disabled: boolean;
  hint: string | undefined;
}) {
  return (
    <>
      <Field label="What was tested" htmlFor="qa-scope">
        <Input
          id="qa-scope"
          required
          aria-describedby={hint}
          value={scope}
          onChange={(event) => setScope(event.target.value)}
          disabled={disabled}
        />
      </Field>
      <Field label="Results" htmlFor="qa-attestation-results">
        <Textarea
          id="qa-attestation-results"
          required
          aria-describedby={hint}
          rows={2}
          value={results}
          onChange={(event) => setResults(event.target.value)}
          disabled={disabled}
        />
      </Field>
    </>
  );
}
