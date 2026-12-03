import { offersDecide, scopeChoicesFor } from "@/lib/agentAccess";
import type { ApiMeta } from "@/lib/types";

/** What the form for a new access starts from and offers, from the installation's /meta. */
export interface AccessDefaults {
  /** The scopes this person may grant. */
  scopeChoices: string[];
  /** Whether the installation lets this person give the key the right to decide in the editor. */
  offerDecide: boolean;
  defaultExpiry: string;
  expiryHint: string;
}

/** A member's limits when /meta could not be read; the server holds the real ones either way. */
const FALLBACK_LIMITS = { default_days: 30, max_days: 365 };

/**
 * The form's defaults for `isAdmin` under `meta`. An administrator's key lasts 90 days unless they
 * say otherwise; a member's lasts what the installation decided. `meta` is undefined only when
 * /meta failed: the form is drawn after it has answered, so it never starts from these fallbacks
 * while the answer is still on its way.
 */
export function accessDefaults(isAdmin: boolean, meta: ApiMeta | undefined): AccessDefaults {
  const limits = meta?.member_token_limits ?? FALLBACK_LIMITS;
  return {
    scopeChoices: scopeChoicesFor(isAdmin, meta),
    offerDecide: offersDecide(isAdmin, meta),
    defaultExpiry: String(isAdmin ? 90 : limits.default_days),
    expiryHint: isAdmin
      ? "Defaults to 90 days. Use 0 for a token that never expires."
      : `Your access expires after ${String(limits.default_days)} days by default and never lasts longer than ${String(limits.max_days)}.`,
  };
}
