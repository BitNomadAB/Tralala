/**
 * How a Ticket's key is set: in the code font and bold, because the key is what people say and
 * search for. A link that is a key (`TICKET_KEY_TYPE`) keeps the link's colour so it still reads
 * as a link; everywhere else the key also takes the text's own colour (`TICKET_KEY_CLASS`), so it
 * stands out from the quiet row around it.
 */
export const TICKET_KEY_TYPE = "font-mono font-semibold";

export const TICKET_KEY_CLASS = `${TICKET_KEY_TYPE} text-[var(--foreground)]`;
