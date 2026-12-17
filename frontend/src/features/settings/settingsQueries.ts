import type { Answerable } from "@/lib/answered";
import {
  useAgents,
  useApiMeta,
  useCredentials,
  useRoleTemplates,
  useTemplates,
  useUsers,
  useWorkInstructions,
} from "@/lib/queries";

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
  const credentials = useCredentials(isAdmin ? "all" : "mine");
  const users = useUsers(isAdmin);
  const queries: Answerable[] = [meta, instructions, templates, roles, agents, credentials];
  return isAdmin ? [...queries, users] : queries;
}
