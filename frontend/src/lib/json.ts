/**
 * The checks for JSON the client reads without a model of its own (an error's details, a stored
 * snapshot, a run's output): each one looks at the value, so nothing is taken on trust.
 */

/** A JSON object: neither null nor an array. */
export function isRecord(value: unknown): value is Readonly<Record<string, unknown>> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** The objects of a JSON array, other entries left out; none when the value is not an array. */
export function records(value: unknown): Readonly<Record<string, unknown>>[] {
  return Array.isArray(value) ? value.filter(isRecord) : [];
}
