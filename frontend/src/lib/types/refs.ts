/**
 * The ids that place a Loop, a column, a Ticket or a discussion, passed together by name so a
 * swapped pair is a type error instead of a request to the wrong address.
 */

/** A Loop on its board. */
export interface LoopRef {
  readonly boardId: string;
  readonly loopId: string;
}

/** A Ticket in its Loop. */
export interface TicketRef extends LoopRef {
  readonly cardId: string;
}

/** A column of a Loop's Kanban. */
export interface ListRef extends LoopRef {
  readonly listId: string;
}

/** A discussion on its board. */
export interface DiscussionRef {
  readonly boardId: string;
  readonly discussionId: string;
}
