/**
 * The typed REST client: one module per domain, composed into the single `api` object every
 * caller uses. `client.ts` holds the envelope, the CSRF header and `ApiError`.
 */
import { accountApi } from "./account";
import { agentsApi } from "./agents";
import { attachmentsApi } from "./attachments";
import { boardsApi } from "./boards";
import { cardsApi } from "./cards";
import { discussionsApi } from "./discussions";
import { eventsApi } from "./events";
import { findApi } from "./find";
import { logApi } from "./log";
import { loopsApi } from "./loops";
import { loopWorkflowApi } from "./loopWorkflow";
import { notesApi } from "./notes";
import { pocApi } from "./poc";
import { privateThreadsApi } from "./privateThreads";
import { referenceApi } from "./reference";
import { returnsApi } from "./returns";
import { templatesApi } from "./templates";
import { ticketWorkApi } from "./ticketWork";
import { workInstructionsApi } from "./workInstructions";

export {
  ApiError,
  beginSession,
  inCurrentSession,
  newIdempotencyKey,
  type ApiResult,
} from "./client";
export { CARD_EVENT_TYPES, DISCUSSION_EVENT_TYPES } from "./events";
export type { AgentConnectionProbe, AgentCreateInput, AgentPatch } from "./agents";
export type {
  BoardTemplateInput,
  BoardTemplatePatch,
  RoleTemplateCreateInput,
  RoleTemplatePatch,
} from "./templates";

export const api = {
  ...accountApi,
  ...boardsApi,
  ...templatesApi,
  ...agentsApi,
  ...loopsApi,
  ...loopWorkflowApi,
  ...cardsApi,
  ...ticketWorkApi,
  ...returnsApi,
  ...notesApi,
  ...attachmentsApi,
  ...discussionsApi,
  ...eventsApi,
  ...privateThreadsApi,
  ...pocApi,
  ...findApi,
  ...logApi,
  ...workInstructionsApi,
  ...referenceApi,
};
