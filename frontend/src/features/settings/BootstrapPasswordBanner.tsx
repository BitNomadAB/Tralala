import { AlertTriangle } from "lucide-react";
import { useApiMeta } from "./settingsQueries";

/**
 * Tells an administrator that the generated first password is still on the server. Only an
 * administrator receives the flag, and the bootstrap account's next password change removes the
 * file, so the banner goes with it. The Settings page draws it only once /meta has answered, so it
 * is there with the cards and never pushes them down.
 */
export function BootstrapPasswordBanner() {
  const metaQuery = useApiMeta();
  if (metaQuery.data?.bootstrap_password_file_present !== true) return null;
  return (
    <p className="flex items-center gap-2 rounded-lg border border-[var(--warning)] p-2 text-xs text-[var(--warning)]">
      <AlertTriangle size={14} aria-hidden="true" className="flex-none" />
      <span>
        The generated administrator password is still stored in{" "}
        <code>&lt;data&gt;/.bootstrap-password</code>. Signed in as the account it was generated
        for, change that password under Your password below: the file is then deleted.
      </span>
    </p>
  );
}
