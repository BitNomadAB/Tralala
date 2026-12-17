from __future__ import annotations

from typing import Literal

from pydantic import Field, ValidationInfo, field_validator

from .common import DeclaredOutModel, Id, LongText, Name, StrictModel

DiscussionStatus = str
# Which threads a board's list keeps: those on the board itself (no Ticket) or those on a Ticket.
DiscussionScope = Literal["board", "ticket"]
# Which threads by state: ``closed`` (their opener closed them) or ``open`` (every other status).
DiscussionState = Literal["open", "closed"]
# Who takes part in a private thread: a local agent (its agent id), a key (the actor id its calls
# carry) or a person (a user's actor id).
ParticipantKindIn = Literal["agent", "key", "person"]


class DiscussionCreate(StrictModel):
    """A thread on a Ticket (``card_id``) or, without one, on the board itself; a thread on the
    board has no Ticket to be named after, so it needs its ``title``."""

    card_id: Id | None = None
    # Checked even when left out, so a thread on the board without a title is refused by name.
    title: Name | None = Field(default=None, validate_default=True)
    goal: LongText = Field(min_length=1)
    human_goal: LongText | None = None
    mode: str = Field(default="manual", pattern="^(manual|roundtable|autonomous)$")
    participant_ids: list[Id] = Field(default_factory=list, max_length=12)
    # Four rounds is where a discussion still adds something: with sequential answers and a review
    # round before consensus, a thread either converges by two or repeats itself.
    max_rounds: int = Field(default=3, ge=1, le=4)

    @field_validator("title")
    @classmethod
    def _title_on_the_board(cls, value: str | None, info: ValidationInfo) -> str | None:
        # ``card_id`` is declared first, so it is in ``data`` unless it failed on its own.
        if value is None and "card_id" in info.data and info.data["card_id"] is None:
            raise ValueError("title is required for a discussion on the board, without a Ticket")
        return value


class PrivateParticipantIn(StrictModel):
    """A participant of a private thread: its kind and its id."""

    kind: ParticipantKindIn
    id: Id


class PrivateDiscussionCreate(StrictModel):
    """A private thread out of a question: its title, its question as the first message and the
    participants besides the one who opens it, who always takes part."""

    title: Name
    question: LongText = Field(min_length=1)
    human_goal: LongText | None = None
    participants: list[PrivateParticipantIn] = Field(min_length=1, max_length=12)


class PrivateParticipantNamed(StrictModel):
    """A participant of a private thread as a worker names it: its kind and its name or its id
    (``discussion_private_names``)."""

    kind: ParticipantKindIn
    name: Name


class PrivateDiscussionNamed(StrictModel):
    """A private thread out of a question with its participants named, as the worker tool
    ``open_private_thread`` takes it."""

    title: Name
    question: LongText = Field(min_length=1)
    human_goal: LongText | None = None
    participants: list[PrivateParticipantNamed] = Field(min_length=1, max_length=12)


class DiscussionRunStart(StrictModel):
    """Run one round by default; ``autonomous`` keeps the loop going until the thread decides.

    A single round runs inline and answers with its result, which is what a worker asking over
    ``/mcp`` wants; ``background`` runs it in the back and answers at once, which is what a
    person pressing Ask wants: the view opens and says the agents are answering.
    """

    rounds: int | None = Field(default=None, ge=1, le=4)
    autonomous: bool = False
    token_budget: int | None = Field(default=None, ge=0, le=5_000_000)
    time_budget_seconds: int | None = Field(default=None, ge=0, le=3600)
    background: bool = False


class DiscussionMessageCreate(StrictModel):
    content: LongText = Field(min_length=1)
    human_content: LongText | None = None
    parent_message_id: Id | None = None
    # The Ticket the message is about, by its id or its key, on the same board.
    ticket: Id | None = None


class DiscussionUpdate(StrictModel):
    """Edit a discussion thread's title and/or opening question."""

    title: Name | None = None
    goal: LongText | None = Field(default=None, min_length=1)
    human_goal: LongText | None = None


class DiscussionMessageUpdate(StrictModel):
    """Edit one live discussion message."""

    content: LongText = Field(min_length=1)
    human_content: LongText | None = None


class DiscussionRouteSet(StrictModel):
    """A global thread's route as its opener or a person sets it: names or ids of project boards,
    code repositories (a name, an address or an id) and registered agents from the installation's
    overview, at most three of each. No name at all clears the route: the thread stays global."""

    boards: list[Name] = Field(default_factory=list[str], max_length=3)
    repositories: list[Name] = Field(default_factory=list[str], max_length=3)
    agents: list[Name] = Field(default_factory=list[str], max_length=3)


class DiscussionReview(StrictModel):
    decision: str = Field(pattern="^(approve|veto|rework)$")
    reason: LongText = ""


class DiscussionParticipantOut(DeclaredOutModel):
    id: str
    participant_id: str
    participant_type: str
    display_name: str
    role_template_id: str | None = None
    role_template_name: str | None = None
    role_source: str = "template"
    system_prompt_sha256: str
    snapshot_at: str


class DiscussionMemberOut(DeclaredOutModel):
    """Who takes part in a private thread: a local agent, a key or a person, by id and name."""

    kind: str
    participant_id: str
    name: str
    joined_at: str


class DiscussionPrivateThreadOut(DeclaredOutModel):
    """A private thread as the question it came out of lists it: its title, whether it is open or
    closed (``state``; ``closed_by_silence`` when its days of silence ran out), who opened it,
    its last activity and who takes part."""

    discussion_id: str
    title: str
    status: str
    state: str
    closed_by_silence: bool = False
    created_by_name: str
    # The opener's kind: person, key or agent.
    created_by_type: str
    created_at: str
    last_activity_at: str
    # What anyone but the opener wrote, not deleted.
    reply_count: int = 0
    participants: list[DiscussionMemberOut] = Field(default_factory=list[DiscussionMemberOut])


class DiscussionRouteKeyOut(DeclaredOutModel):
    """A key a global question's route reaches: it worked with one of the routed boards within the
    window. Its actor id (what a private thread names it by), its name and the names of those
    routed boards, in the route's order."""

    actor_id: str
    name: str
    boards: list[str] = Field(default_factory=list[str])


class DiscussionPrivateListOut(DeclaredOutModel):
    items: list[DiscussionPrivateThreadOut]
    total: int


class DiscussionAnswerOut(DeclaredOutModel):
    """A participant's answer in the standard (version 1), stored beside its prose.

    ``format``: ``structured`` (valid at once), ``repaired`` (valid after one repair) or ``prose``
    (never valid: ``position`` is ``unclear`` and ``problem`` says what was wrong).
    """

    version: int = 1
    format: str
    position: str
    recommendation: str = ""
    pros: list[str] = Field(default_factory=list[str])
    cons: list[str] = Field(default_factory=list[str])
    conditions: list[str] = Field(default_factory=list[str])
    open_questions: list[str] = Field(default_factory=list[str])
    confidence: str | None = None
    problem: str | None = None


class DiscussionRoutePointOut(DeclaredOutModel):
    """A board, repository or agent a route names: its id and its name when it was routed."""

    id: str
    name: str


class DiscussionRouteOut(DeclaredOutModel):
    """Where a global thread is routed, who set it (``role``, ``opener`` or ``person``; null
    before anyone did) and when. Three empty lists: the thread is not routed and stays global."""

    boards: list[DiscussionRoutePointOut] = Field(default_factory=list[DiscussionRoutePointOut])
    repositories: list[DiscussionRoutePointOut] = Field(
        default_factory=list[DiscussionRoutePointOut]
    )
    agents: list[DiscussionRoutePointOut] = Field(default_factory=list[DiscussionRoutePointOut])
    source: str | None = None
    changed_at: str | None = None


class DiscussionRoutingOut(DeclaredOutModel):
    """What an organisation role's answer on a global thread said about where the question
    belongs: its guidance in plain words, the route as Tralala checked it against the overview,
    and the names that were struck because the overview does not hold them."""

    guidance: str
    route: DiscussionRouteOut
    struck: list[str] = Field(default_factory=list[str])


class DiscussionRolesOut(DeclaredOutModel):
    """Where the organisation's roles stand on a global thread: ``no_roles``, ``answering``,
    ``answered``, ``failed`` or ``not_started``, why, and a plain sentence for people."""

    state: str
    reason: str | None = None
    message: str


class DiscussionStanceOut(DeclaredOutModel):
    """One participant's latest answer: where it stands and what it recommends."""

    participant_id: str
    participant: str
    position: str
    recommendation: str = ""
    confidence: str | None = None
    format: str
    message_id: str
    round_number: int = 0


class DiscussionPointOut(DeclaredOutModel):
    text: str
    participants: list[str] = Field(default_factory=list[str])


class DiscussionSuggestionOut(DeclaredOutModel):
    verdict: str
    reason: str


class DiscussionSynthesisOut(DeclaredOutModel):
    """Decision support Tralala computes after a round from the latest answers; a suggestion,
    never a decision."""

    version: int = 1
    kind: str = "decision_support"
    written_by: str = "tralala"
    round_id: str | None = None
    round_number: int
    thread_round: int
    suggestion: DiscussionSuggestionOut
    counts: dict[str, int] = Field(default_factory=dict[str, int])
    go: list[DiscussionStanceOut] = Field(default_factory=list[DiscussionStanceOut])
    stop: list[DiscussionStanceOut] = Field(default_factory=list[DiscussionStanceOut])
    unclear: list[DiscussionStanceOut] = Field(default_factory=list[DiscussionStanceOut])
    conditions: list[DiscussionPointOut] = Field(default_factory=list[DiscussionPointOut])
    open_questions: list[DiscussionPointOut] = Field(default_factory=list[DiscussionPointOut])
    missing: list[str] = Field(default_factory=list[str])


class DiscussionVoteOut(DeclaredOutModel):
    participant_id: str
    display_name: str | None = None
    position: str
    justification: str = ""
    round_number: int = 0
    created_at: str


class DiscussionRefTicketOut(DeclaredOutModel):
    """The Ticket a message points at."""

    card_id: str
    ticket_key: str | None = None
    title: str
    loop_id: str


class DiscussionMessageOut(DeclaredOutModel):
    id: str
    parent_message_id: str | None = None
    author_actor_id: str
    author_type: str
    author_name: str
    author_role: str | None = None
    content: str
    human_content: str | None = None
    status: str
    model: str | None = None
    round_number: int = 0
    created_at: str
    # When the message was last edited; null while it never was.
    edited_at: str | None = None
    # A participant's structured answer; null for a person's message and an answer before it.
    answer: DiscussionAnswerOut | None = None
    # Written while the thread was closed: a comment after its opener closed it.
    after_closed: bool = False
    # The Ticket the message points at; null when it points at none (or that Ticket is gone).
    ref_ticket: DiscussionRefTicketOut | None = None
    # An organisation role's guidance and checked route on a global thread; null otherwise.
    routing: DiscussionRoutingOut | None = None


class DiscussionRoundOut(DeclaredOutModel):
    id: str
    run_id: str
    round_number: int
    status: str
    answers: int = 0
    failures: int = 0
    repeats: int = 0
    tokens_used: int = 0
    elapsed_ms: int = 0
    created_at: str
    finished_at: str
    synthesis: DiscussionSynthesisOut | None = None


class DiscussionRunOut(DeclaredOutModel):
    id: str
    discussion_id: str
    status: str
    autonomy: bool = False
    rounds_requested: int = 1
    rounds_completed: int = 0
    token_budget: int | None = None
    tokens_used: int = 0
    time_budget_seconds: int | None = None
    elapsed_ms: int = 0
    stop_reason: str | None = None
    error: str | None = None
    started_by_name: str
    created_at: str
    started_at: str
    finished_at: str | None = None
    rounds: list[DiscussionRoundOut] = Field(default_factory=list[DiscussionRoundOut])


class DiscussionRunListOut(DeclaredOutModel):
    items: list[DiscussionRunOut]
    total: int


class DiscussionEventOut(DeclaredOutModel):
    seq: int
    id: str
    discussion_id: str
    type: str
    payload: dict[str, object] = Field(default_factory=dict)
    actor_id: str | None = None
    actor_type: str | None = None
    actor_name: str | None = None
    created_at: str


class DiscussionEventListOut(DeclaredOutModel):
    items: list[DiscussionEventOut]
    total: int


class DiscussionReplyAuthorOut(DeclaredOutModel):
    """Who wrote a thread's newest reply: a name and an actor type (``user`` for a person and a
    person's key, ``agent`` for a local agent, ``service``)."""

    name: str
    type: str


class DiscussionOut(DeclaredOutModel):
    id: str
    # Null for a thread on the board itself.
    card_id: str | None = None
    card_title: str | None = None
    ticket_key: str | None = None
    loop_id: str | None = None
    loop_key: str | None = None
    loop_name: str | None = None
    title: str
    goal: str
    human_goal: str | None = None
    mode: str
    status: str
    run_state: str = "idle"
    created_by_actor_id: str
    created_by_name: str
    # The kind of whoever opened it (person, key or agent), as ``closed_by_type`` names a close.
    created_by_type: str
    max_rounds: int
    round_count: int = 0
    tokens_used: int = 0
    elapsed_ms: int = 0
    created_at: str
    updated_at: str
    last_activity_at: str
    # When the opener closed the thread; null while it is not closed.
    closed_at: str | None = None
    # The kind of whoever closed it (person, key or agent); null while it is open and for a
    # private thread closed by its silence.
    closed_by_type: str | None = None
    # ``open`` or ``closed``: a private thread counts as closed once its days of silence ran out
    # (``closed_by_silence``), computed when it is read.
    state: str = "open"
    closed_by_silence: bool = False
    # ``open`` or ``private``; a private thread names the question it came out of and who takes
    # part (``members``, every kind; ``participants`` stays the local agents of a round).
    visibility: str = "open"
    parent_discussion_id: str | None = None
    # The title of the question a private thread came out of; null for any other thread.
    parent_title: str | None = None
    members: list[DiscussionMemberOut] = Field(default_factory=list[DiscussionMemberOut])
    # In a question's detail: the private threads opened out of it that the reader may read.
    private_threads: list[DiscussionPrivateThreadOut] = Field(
        default_factory=list[DiscussionPrivateThreadOut]
    )
    # In a routed global question's detail, for a signed-in person only: the keys its route
    # reaches, which a person may name in a private thread out of it. Empty for a key's call.
    route_keys: list[DiscussionRouteKeyOut] = Field(default_factory=list[DiscussionRouteKeyOut])
    # For the one who asks: someone else wrote something after their read marker (or they have
    # none), and whether they opened the thread. Both false where no reader is known.
    unread: bool = False
    opened_by_me: bool = False
    participant_count: int = 0
    message_count: int = 0
    # What anyone but the opener wrote, not deleted (an agent's answer too; the entry a participant
    # that could not answer leaves is a message, not a reply), and who wrote the newest of it;
    # null before any reply.
    reply_count: int = 0
    last_reply_by: DiscussionReplyAuthorOut | None = None
    # Who recorded the newest outcome (approve, veto or rework); null before any decision.
    decided_by_name: str | None = None
    # Set on a message response: started, already_running, thread_closed or no_participants.
    auto_run: str | None = None
    # A global thread's: where the organisation's roles stand and where the thread is routed.
    # Absent on a thread on any other board.
    roles: DiscussionRolesOut | None = None
    route: DiscussionRouteOut | None = None
    participants: list[DiscussionParticipantOut] = Field(
        default_factory=list[DiscussionParticipantOut]
    )
    messages: list[DiscussionMessageOut] = Field(default_factory=list[DiscussionMessageOut])
    # The newest round's decision support, each participant's current position, and the history
    # of position changes.
    synthesis: DiscussionSynthesisOut | None = None
    positions: list[DiscussionStanceOut] = Field(default_factory=list[DiscussionStanceOut])
    votes: list[DiscussionVoteOut] = Field(default_factory=list[DiscussionVoteOut])
    active_run: DiscussionRunOut | None = None
    runs: list[DiscussionRunOut] = Field(default_factory=list[DiscussionRunOut])


class DiscussionListOut(DeclaredOutModel):
    items: list[DiscussionOut]
    total: int = Field(
        description="Every thread the same filters find for the caller, not only those sent"
    )


class DiscussionReadOut(DeclaredOutModel):
    """The reader's marker on a thread, set at ``last_read_at``: every message the thread held
    then is read, and anything written after it is new, in the same second too."""

    discussion_id: str
    actor_id: str
    last_read_at: str


class DiscussionInboxCountsOut(DeclaredOutModel):
    """How the newest round's answers stand; before a round every participant is missing."""

    go: int = 0
    stop: int = 0
    unclear: int = 0
    missing: int = 0


class DiscussionInboxRowOut(DeclaredOutModel):
    """One thread in the Discussions inbox, on any board the person may read.

    ``waits_for``: ``nobody`` (closed by its opener, or no local agent takes part, or approved,
    vetoed or rework requested), ``agents`` (a run is running or paused) or ``your_decision``
    (otherwise). ``verdict`` is the newest round's suggested verdict, null before a round.
    ``unread``: someone else wrote after the reader's marker, or the reader has none;
    ``opened_by_me``: the reader opened the thread.
    """

    discussion_id: str
    board_id: str
    board_name: str
    loop_id: str | None = None
    loop_key: str | None = None
    loop_name: str | None = None
    card_id: str | None = None
    ticket_key: str | None = None
    card_title: str | None = None
    # The thread's title, a few plain words; ``question`` is the whole opening question.
    title: str
    question: str
    status: str
    visibility: str = "open"
    parent_discussion_id: str | None = None
    run_state: str = "idle"
    verdict: str | None = None
    counts: DiscussionInboxCountsOut
    participant_count: int = 0
    reply_count: int = 0
    last_reply_by: DiscussionReplyAuthorOut | None = None
    round_count: int = 0
    max_rounds: int
    asked_by_name: str
    # The kind of whoever opened it: person, key or agent.
    asked_by_type: str
    # When it was opened.
    created_at: str
    last_activity_at: str
    decided_by_name: str | None = None
    waits_for: str
    unread: bool = False
    opened_by_me: bool = False


class DiscussionInboxOut(DeclaredOutModel):
    """At most 200 rows: those that wait for a decision, then those the agents are talking in,
    then those that wait for nobody, each group unread first, then newest activity first;
    ``total`` counts every row."""

    items: list[DiscussionInboxRowOut]
    total: int
