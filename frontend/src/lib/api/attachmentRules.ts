/**
 * What the server accepts as a Ticket attachment, checked before a file is sent so a person is not
 * made to wait for a refusal the client can already see. The rules are the server's own, from
 * `GET /meta` (`attachments`: the per-file limit and the allowlist), never a copy kept here. The
 * server stays the authority: it also checks the first bytes against the extension and the board's
 * total, and its 422/413 is shown as it words it.
 */

import type { AttachmentRules } from "../types";

/** The extensions the server accepts, in the order it lists them, for the picker and the reason. */
export function attachmentExtensions(rules: AttachmentRules): string[] {
  return Object.keys(rules.types);
}

/** The content types that show a thumbnail. */
const IMAGE_TYPES: ReadonlySet<string> = new Set(["image/jpeg", "image/png", "image/gif"]);

export function isImageType(contentType: string): boolean {
  return IMAGE_TYPES.has(contentType);
}

/**
 * A file name's extension as the server reads it: lower case, after the leading dots it strips
 * from a name ("" when there is none).
 */
export function extensionOf(name: string): string {
  const bare = name.replace(/^\.+/, "");
  const dot = bare.lastIndexOf(".");
  return dot > 0 ? bare.slice(dot).toLowerCase() : "";
}

/** A size in a readable unit: bytes below 1 KB, then KB or MB with one decimal (1 KB = 1024 B). */
export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/**
 * Why the server would refuse this file, or null when it may be sent. Without the rules (`/meta`
 * has not answered) only an empty file is stopped here, and the server judges the rest.
 */
export function attachmentRefusal(
  file: Pick<File, "name" | "size">,
  rules: AttachmentRules | undefined,
): string | null {
  if (rules !== undefined && !Object.hasOwn(rules.types, extensionOf(file.name))) {
    const allowed = attachmentExtensions(rules).join(" ");
    return `This type of file cannot be attached. Allowed: ${allowed}.`;
  }
  if (file.size === 0) return "The file is empty.";
  if (rules !== undefined && file.size > rules.max_bytes) {
    return `The file is ${formatSize(file.size)}; the limit is ${formatSize(rules.max_bytes)} per file.`;
  }
  return null;
}

/**
 * The `Content-Type` an upload declares: the file's own type, or the allowlist's for its
 * extension when the browser gives none (it often does not for .md).
 */
export function uploadContentType(
  file: Pick<File, "name" | "type">,
  types: Readonly<Record<string, string>> | undefined,
): string {
  return (file.type || types?.[extensionOf(file.name)]) ?? "application/octet-stream";
}

/** What a person calls each accepted extension, for the line under a drop zone. */
const KINDS: Readonly<Record<string, string>> = {
  ".docx": "documents",
  ".ppt": "presentations",
  ".pptx": "presentations",
  ".xlsx": "spreadsheets",
  ".pdf": "PDF",
  ".txt": "text",
  ".md": "Markdown",
  ".json": "JSON",
  ".jpg": "images",
  ".jpeg": "images",
  ".png": "images",
  ".gif": "images",
};

/**
 * The kinds of file the server accepts and the size limit, in words: "Documents, presentations,
 * spreadsheets, PDF, text, Markdown, JSON and images, up to 8 MB each." An extension without a
 * word of its own is named as it is.
 */
export function attachmentKindsText(rules: AttachmentRules): string {
  const kinds = [...new Set(attachmentExtensions(rules).map((ext) => KINDS[ext] ?? ext))];
  const last = kinds.pop() ?? "";
  const named = kinds.length > 0 ? `${kinds.join(", ")} and ${last}` : last;
  const size = formatSize(rules.max_bytes).replace(".0 ", " ");
  return `${named.charAt(0).toUpperCase()}${named.slice(1)}, up to ${size} each.`;
}
