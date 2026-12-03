import { useQuery } from "@tanstack/react-query";
import type { Answerable } from "@/lib/answered";
import { api } from "@/lib/api";
import { useAgents, useRoleTemplates, useTemplates, useWorkInstructions } from "@/lib/queries";

/**
 * What the installation says about itself (`/meta`): the scopes a key may hold, a member's limits,
 * whether the generated first password is still there. One query for every card that reads it.
 */
export function useApiMeta() {
  return useQuery({
    queryKey: ["api-meta"],
    queryFn: () => api.meta(),
    staleTime: 5 * 60_000,
  });
}

/** The agent access an administrator sees (every key) or a member sees (their own). */
export function useCredentials(isAdmin: boolean) {
  return useQuery({
    queryKey: ["credentials", isAdmin ? "all" : "mine"],
    queryFn: () => (isAdmin ? api.listCredentials() : api.listMyCredentials()),
  });
}

/** The installation's accounts; only an administrator asks for them. */
export function useUsers(enabled = true) {
  return useQuery({ queryKey: ["users"], queryFn: () => api.listUsers(), enabled });
}

/**
 * Every query the Settings page's cards draw from, as the cards ask for them, so the page can wait
 * for all of them under one placeholder: a screen reader hears one "Loading" and no card or
 * banner comes in late and pushes the others down. The accounts are asked for, and waited on,
 * only for an administrator.
 */
export function useSettingsQueries(isAdmin: boolean): Answerable[] {
  const meta = useApiMeta();
  const instructions = useWorkInstructions();
  const templates = useTemplates();
  const roles = useRoleTemplates();
  const agents = useAgents();
  const credentials = useCredentials(isAdmin);
  const users = useUsers(isAdmin);
  const queries: Answerable[] = [meta, instructions, templates, roles, agents, credentials];
  return isAdmin ? [...queries, users] : queries;
}
