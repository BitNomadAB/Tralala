/**
 * The documents and notes of a record's snapshot, read from its envelope. The envelope is stored
 * JSON from whenever the Loop was completed or imported, so each entry is checked rather than
 * trusted: a text that is not there is null, which the dialog says is unreadable, instead of an
 * empty text or a dialog that fails to draw.
 */

/** A document of the snapshot; `content` is null when the snapshot holds no text for it. */
export interface SnapshotDocument {
  kind: string;
  content: string | null;
}

/** A Loop note of the snapshot; `content` is null when the snapshot holds no text for it. */
export interface SnapshotNote {
  id: string;
  author_name: string;
  content: string | null;
}

function records(value: unknown): Record<string, unknown>[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item: unknown) =>
    typeof item === "object" && item !== null && !Array.isArray(item)
      ? [item as Record<string, unknown>]
      : [],
  );
}

function text(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

/**
 * The documents with something to show: a document whose text is empty was never written and is
 * left out; one whose text is missing is kept, as unreadable.
 */
export function snapshotDocuments(envelope: Record<string, unknown>): SnapshotDocument[] {
  return records(envelope.documents).flatMap((entry) => {
    const content = text(entry.content);
    if (content === "") return [];
    return [{ kind: text(entry.kind) ?? "document", content }];
  });
}

/** The Loop's notes; a record from before the Loop notes existed has none. */
export function snapshotNotes(envelope: Record<string, unknown>): SnapshotNote[] {
  return records(envelope.notes).map((entry, index) => ({
    id: text(entry.id) ?? `note-${String(index)}`,
    author_name: text(entry.author_name) ?? "Unknown author",
    content: text(entry.content),
  }));
}
