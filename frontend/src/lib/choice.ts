/**
 * A value read as one of a fixed set of words: an agent's tool input, or the value of a `<select>`.
 * The value is checked against the words, never asserted to be one of them.
 */

/** `value` when it is one of `choices`; undefined for anything else, absent included. */
export function choiceOf<T extends string>(choices: readonly T[], value: unknown): T | undefined {
  return choices.find((choice) => choice === value);
}

/** The refusal of a value outside `choices`, naming the words `field` takes. */
export function choiceRefusal(field: string, choices: readonly string[]): Error {
  return new Error(`${field} is one of ${choices.join(", ")}.`);
}

/**
 * `value` when it is one of `choices`, undefined when it is absent (undefined or null). Any other
 * value is refused (`choiceRefusal`), so whoever sent it is told rather than having it dropped.
 */
export function givenChoice<T extends string>(
  field: string,
  choices: readonly T[],
  value: unknown,
): T | undefined {
  if (value === undefined || value === null) return undefined;
  const chosen = choiceOf(choices, value);
  if (chosen === undefined) throw choiceRefusal(field, choices);
  return chosen;
}

/**
 * A `<select>`'s change handler that hands on the chosen value when it is one of `choices` and
 * ignores any other, which the select's own options never give.
 */
export function onChoice<T extends string>(
  choices: readonly T[],
  choose: (value: T) => void,
): (event: { target: { value: string } }) => void {
  return (event) => {
    const value = choiceOf(choices, event.target.value);
    if (value !== undefined) choose(value);
  };
}
