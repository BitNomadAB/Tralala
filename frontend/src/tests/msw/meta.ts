import type { ApiMeta, AttachmentRules } from "@/lib/types";

/** The attachment rules `/meta` answers by default: the server's allowlist and 8 MiB a file. */
export const ATTACHMENT_RULES: AttachmentRules = {
  max_bytes: 8 * 1024 * 1024,
  types: {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".json": "application/json",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
  },
};

/** `/meta` as a member reads it. */
export const META: ApiMeta = {
  api_version: "v1",
  scopes: [],
  token_scopes: [],
  member_token_scopes: [],
  member_token_limits: { live: 5, default_days: 30, max_days: 365 },
  can_issue_tokens: true,
  editor_decisions: false,
  attachments: ATTACHMENT_RULES,
  features: {},
};
