"""Private threads, on the fakes: one is opened out of a question with a local agent, a key and a
person as participants and the question lists it; who may open one and what is refused; the one
who asked it or a person closes it, and the kind of whoever closed it is kept; after seven days of
silence it counts as closed, computed when it is read, it is still there, and a comment after that
is marked as written after the close and leaves it closed."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TypeIs

import pytest

from app.core.config import Settings
from app.core.context import ActorContext
from app.core.errors import Conflict, Forbidden, ValidationFailure
from app.db.generated.board import DiscussionMessagesRow, DiscussionThreadsRow
from app.db.generated.registry import BoardWorkRow
from app.schemas.discussions import (
    DiscussionCreate,
    DiscussionMessageCreate,
    DiscussionRouteSet,
    PrivateDiscussionCreate,
)
from app.services.agents import AgentService
from app.services.board_work import BoardWorkService
from app.services.discussion_privacy import SILENCE, effective, silent_close
from app.services.discussion_private_threads import (
    NOT_IN_QUESTION,
    PARENT_ON_TICKET,
    PARENT_PRIVATE,
    PARTICIPANT_UNKNOWN,
)
from app.services.discussion_reading import DiscussionFilters
from app.services.discussion_route_access import WriteReach
from app.services.discussion_thread_changes import ROUTE_PRIVATE
from app.services.discussions import DiscussionEntry, DiscussionService
from app.services.events import EventService
from app.services.find import FindService
from app.services.orchestrator import Orchestrator
from app.services.organisation_overview import OrganisationOverviewService
from app.services.runs import RunService
from tests.unit.clocks import moment
from tests.unit.fakes.board import (
    BoardState,
    FakeBoardChecks,
    FakeBoardUnitOfWork,
    card_row,
    discussion_row,
    list_row,
)
from tests.unit.fakes.registry import FakeRegistryUnitOfWork, actor_row, registry_unit_of_work
from tests.unit.test_agent_tools_global_threads import Boards
from tests.unit.test_discussion_services import Ids, ScriptedAgents
from tests.unit.test_global_roles import (
    GLOBAL,
    NOW,
    OPENER,
    PROJECT,
    RunSettings,
    project_state,
    registry,
)
from tests.unit.unit_settings import UNIT_SETTINGS

READ_WRITE = frozenset({"discussions:read", "discussions:write"})
# The question's opener is ``OPENER``, a key. Codex is a second key, Shop's key works with the Shop
# board, Ada and Bo are people, and Lead is a local agent with a board role.
CODEX = ActorContext(
    actor_id="key-codex",
    actor_type="agent",
    actor_name="Codex",
    scopes=READ_WRITE,
    credential_id="cred-codex",
)
SHOP_KEY = ActorContext(
    actor_id="key-shop",
    actor_type="agent",
    actor_name="Shop agent",
    scopes=READ_WRITE,
    credential_id="cred-shop",
)
ADA = ActorContext(
    actor_id="user-ada", actor_type="user", actor_name="Ada", scopes=READ_WRITE, role="member"
)
BO = ActorContext(
    actor_id="user-bo", actor_type="user", actor_name="Bo", scopes=READ_WRITE, role="member"
)
LEAD = "agent-lead"
# A round of an organisation role: an internal actor with the role's agent id and no key.
COORDINATOR = ActorContext(
    actor_id="agent-coord", actor_type="agent", actor_name="Coordinator", scopes=READ_WRITE
)
SEVEN_DAYS_LATER = "2026-12-09T09:00:00Z"
"""``SILENCE`` after ``NOW``: the moment a thread silent since ``NOW`` counts as closed."""
JUST_BEFORE = "2026-12-09T08:59:59Z"


class Clock:
    """The time the services read; a test moves it."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return moment(self.now)


@dataclass
class Private:
    clock: Clock
    boards: Boards
    discussions: DiscussionService
    runs: RunService
    question: str
    agent: AgentService
    events: EventService
    find: FindService
    checks: FakeBoardChecks
    scripted: ScriptedAgents

    def global_state(self) -> BoardState:
        return self.boards.stores[GLOBAL].state


def private_world(settings: Settings) -> Private:
    """A global question asked by ``OPENER`` without the roles' round, the organisation roles set
    up; Codex, Shop's key, Ada and Bo are in the registry, and Shop's key worked with the Shop
    board. The Shop board holds a Ticket."""
    state = registry(roles=True)
    for key in (CODEX, SHOP_KEY, OPENER):
        state.actors[key.actor_id] = actor_row(key.actor_id, type_="agent", name=key.actor_name)
    for person in (ADA, BO):
        state.actors[person.actor_id] = actor_row(person.actor_id, name=person.actor_name)
    state.board_work[(SHOP_KEY.actor_id, PROJECT)] = BoardWorkRow(
        actor_id=SHOP_KEY.actor_id, board_id=PROJECT, worked_at=NOW
    )
    store = registry_unit_of_work(state)
    project = project_state()
    project.lists["list-1"] = list_row("list-1", "loop-open", 0)
    project.cards["card-1"] = card_row("card-1", "list-1", "loop-open")
    boards = Boards(
        {
            PROJECT: FakeBoardUnitOfWork(project, databases=(PROJECT,)),
            GLOBAL: FakeBoardUnitOfWork(BoardState(), databases=(GLOBAL,)),
        }
    )
    clock = Clock()
    ids = Ids()
    work = BoardWorkService(
        FakeRegistryUnitOfWork(state), clock=lambda: datetime(2026, 12, 2, 9, tzinfo=UTC)
    )
    scripted = ScriptedAgents()
    engine = Orchestrator(
        UNIT_SETTINGS,
        boards,
        store,
        call_completion=scripted,
        clock=clock,
        new_id=ids,
        monotonic=lambda: 0.0,
    )
    checks = FakeBoardChecks()
    agent = AgentService(settings, store)
    # As the composition root builds them: the run service first, with the same reading of the
    # boards the discussion service is given.
    reach = WriteReach(work)
    events = EventService(checks, boards, clock=clock, new_id=ids)
    runs = RunService(
        RunSettings(),
        checks,
        engine,
        boards,
        events,
        write_reach=reach,
        standing=lambda _actor, _scope: True,
        clock=clock,
        new_id=ids,
    )
    runs.shutdown()
    discussions = DiscussionService(
        checks,
        agent,
        boards,
        store,
        runs=runs,
        events=events,
        overview=OrganisationOverviewService(store, boards, work).read,
        reach=reach,
        clock=clock,
        new_id=ids,
    )
    question = discussions.create(OPENER, GLOBAL, asking(), start_roles=False)
    return Private(
        clock,
        boards,
        discussions,
        runs,
        str(question["id"]),
        agent,
        events,
        FindService(boards, store, clock=clock),
        checks,
        scripted,
    )


def asking(**extra: object) -> DiscussionCreate:
    return DiscussionCreate.model_validate(
        {
            "title": "Who owns the payment API?",
            "goal": "Two projects call it.",
            "human_goal": "Two projects call it.",
            **extra,
        }
    )


def follow_up(*participants: tuple[str, str]) -> PrivateDiscussionCreate:
    return PrivateDiscussionCreate.model_validate(
        {
            "title": "Shop and Billing, the details",
            "question": "Which of you changes the refund call?",
            "human_goal": "Which of you changes the refund call?",
            "participants": [{"kind": kind, "id": member} for kind, member in participants],
        }
    )


ALL_THREE = (("agent", LEAD), ("key", CODEX.actor_id), ("person", ADA.actor_id))


def open_private(
    w: Private,
    actor: ActorContext = OPENER,
    participants: Sequence[tuple[str, str]] = ALL_THREE,
    *,
    board_id: str = GLOBAL,
    parent: str | None = None,
) -> DiscussionEntry:
    payload = follow_up(*participants)
    return w.discussions.create_private(actor, board_id, parent or w.question, payload)


def _is_mapping(value: object) -> TypeIs[Mapping[str, object]]:
    return isinstance(value, Mapping)


def _is_list(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def items(value: object) -> list[Mapping[str, object]]:
    """A list of objects in an answer, each read as a mapping."""
    assert _is_list(value)
    found: list[Mapping[str, object]] = []
    for item in value:
        assert _is_mapping(item)
        found.append(item)
    return found


def members(entry: DiscussionEntry) -> list[tuple[object, object, object]]:
    return [(m["kind"], m["participant_id"], m["name"]) for m in items(entry["members"])]


def say(w: Private, actor: ActorContext, thread_id: str, content: str = "Billing does.") -> None:
    w.discussions.add_message(
        actor,
        GLOBAL,
        discussion_id=thread_id,
        payload=DiscussionMessageCreate(content=content, human_content=content),
    )


def messages_of(w: Private, thread_id: str) -> list[DiscussionMessagesRow]:
    return [m for m in w.global_state().discussion_messages if m.discussion_id == thread_id]


def stored(w: Private, thread_id: str) -> DiscussionThreadsRow:
    return w.global_state().discussions[thread_id]


# --- acceptance 1: created out of a question with all three kinds, and the question lists it -----


def test_a_private_thread_is_opened_out_of_a_question_with_an_agent_a_key_and_a_person(
    settings: Settings,
) -> None:
    w = private_world(settings)

    entry = open_private(w)

    assert entry["visibility"] == "private"
    assert entry["parent_discussion_id"] == w.question
    assert (entry["state"], entry["status"], entry["closed_by_silence"]) == ("open", "open", False)
    assert entry["card_id"] is None
    # The opener takes part first, as a key, then everyone named, each with its kind and name.
    assert members(entry) == [
        ("key", OPENER.actor_id, "Claude"),
        ("agent", LEAD, "Lead"),
        ("key", CODEX.actor_id, "Codex"),
        ("person", ADA.actor_id, "Ada"),
    ]
    # Only the local agent answers in a round: it alone is a participant of the round.
    assert entry["participant_count"] == 1
    thread_id = str(entry["id"])
    (agent,) = [
        row
        for row in w.global_state().participants
        if row.discussion_id == thread_id and row.participant_type == "agent"
    ]
    assert (agent.participant_id, agent.role_template_name) == (LEAD, "Lead Developer")
    assert agent.system_prompt
    (first,) = messages_of(w, thread_id)
    assert (first.author_actor_id, first.content) == (
        OPENER.actor_id,
        "Which of you changes the refund call?",
    )

    question = w.discussions.get(GLOBAL, discussion_id=w.question, reader=ADA)
    (child,) = w.discussions.private_threads(GLOBAL, discussion_id=w.question, reader=ADA)
    assert child["discussion_id"] == thread_id
    assert child["state"] == "open"
    assert [p["name"] for p in child["participants"]] == ["Claude", "Lead", "Codex", "Ada"]
    # The row a person reads names who opened it by kind, and counts what the others wrote.
    assert (child["created_by_name"], child["created_by_type"], child["reply_count"]) == (
        "Claude",
        "key",
        0,
    )
    assert question.get("private_threads") == [child]
    say(w, ADA, thread_id)
    (replied,) = w.discussions.private_threads(GLOBAL, discussion_id=w.question, reader=ADA)
    assert replied["reply_count"] == 1
    # A question is no private thread and names no parent; it has no members of its own.
    assert (question["visibility"], question["parent_discussion_id"]) == ("open", None)
    assert question["members"] == []


def test_a_private_thread_can_live_on_a_projects_board(settings: Settings) -> None:
    w = private_world(settings)
    on_shop = w.discussions.create(ADA, PROJECT, asking(), start_roles=False)

    entry = open_private(
        w, ADA, (("key", CODEX.actor_id),), board_id=PROJECT, parent=str(on_shop["id"])
    )

    assert members(entry) == [("person", ADA.actor_id, "Ada"), ("key", CODEX.actor_id, "Codex")]
    shop = w.discussions.private_threads(PROJECT, discussion_id=str(on_shop["id"]), reader=ADA)
    assert [child["discussion_id"] for child in shop] == [entry["id"]]


def test_each_participant_is_named_once_and_the_opener_always_takes_part(
    settings: Settings,
) -> None:
    w = private_world(settings)

    entry = open_private(
        w, OPENER, (("key", OPENER.actor_id), ("key", CODEX.actor_id), ("key", CODEX.actor_id))
    )

    assert members(entry) == [("key", OPENER.actor_id, "Claude"), ("key", CODEX.actor_id, "Codex")]
    assert entry["participant_count"] == 0


# --- who may open one, and what is refused ------------------------------------------------------


def test_a_person_a_key_that_wrote_in_the_question_and_a_key_its_route_reaches_may_open_one(
    settings: Settings,
) -> None:
    w = private_world(settings)
    one = (("key", OPENER.actor_id),)

    open_private(w, ADA, one)
    say(w, CODEX, w.question)
    open_private(w, CODEX, one)
    w.discussions.set_route(
        ADA, GLOBAL, discussion_id=w.question, payload=DiscussionRouteSet(boards=["Shop"])
    )
    open_private(w, SHOP_KEY, one)
    # A local agent that takes part in the question: an organisation role's step.
    w.global_state().participants.append(
        w.global_state().participants[-1].__replace__(
            id="p-coord",
            discussion_id=w.question,
            participant_id=COORDINATOR.actor_id,
            participant_type="agent",
        )
    )
    open_private(w, COORDINATOR, one)

    assert len(w.discussions.private_threads(GLOBAL, discussion_id=w.question, reader=ADA)) == 4


def test_a_key_that_neither_asked_nor_wrote_nor_is_routed_may_not_open_one(
    settings: Settings,
) -> None:
    w = private_world(settings)

    with pytest.raises(Forbidden) as refused:
        open_private(w, SHOP_KEY, (("key", OPENER.actor_id),))
    with pytest.raises(Forbidden) as agent:
        open_private(w, COORDINATOR, (("key", OPENER.actor_id),))

    assert (refused.value.status_code, refused.value.code) == (403, NOT_IN_QUESTION)
    assert agent.value.code == NOT_IN_QUESTION
    assert w.discussions.private_threads(GLOBAL, discussion_id=w.question, reader=ADA) == []


def test_a_private_thread_is_never_the_question_of_another_nor_is_a_thread_on_a_ticket(
    settings: Settings,
) -> None:
    w = private_world(settings)
    private = open_private(w)
    on_ticket = w.discussions.create(ADA, PROJECT, asking(card_id="card-1"), start_roles=False)

    with pytest.raises(Conflict) as nested:
        open_private(w, ADA, parent=str(private["id"]))
    with pytest.raises(Conflict) as ticket:
        open_private(w, ADA, board_id=PROJECT, parent=str(on_ticket["id"]))

    assert (nested.value.status_code, nested.value.code) == (409, PARENT_PRIVATE)
    assert ticket.value.code == PARENT_ON_TICKET


def test_an_unknown_or_disabled_participant_and_naming_only_yourself_are_refused(
    settings: Settings,
) -> None:
    w = private_world(settings)
    for wrong in (
        ("agent", "agent-off"),  # disabled
        ("agent", CODEX.actor_id),  # a key is no local agent
        ("key", BO.actor_id),  # a person is no key
        ("person", CODEX.actor_id),  # a key is no person
        ("person", "user-nobody"),
    ):
        with pytest.raises(ValidationFailure) as refused:
            open_private(w, ADA, (wrong,))
        assert (refused.value.status_code, refused.value.code) == (422, PARTICIPANT_UNKNOWN)
        assert refused.value.details == {
            "field": "participants",
            "kind": wrong[0],
            "id": wrong[1],
        }
    with pytest.raises(ValidationFailure):
        open_private(w, ADA, (("person", ADA.actor_id),))
    assert w.discussions.private_threads(GLOBAL, discussion_id=w.question, reader=ADA) == []


def test_a_private_thread_has_no_route_of_its_own(settings: Settings) -> None:
    w = private_world(settings)
    thread_id = str(open_private(w)["id"])

    with pytest.raises(Conflict) as refused:
        w.discussions.set_route(
            OPENER, GLOBAL, discussion_id=thread_id, payload=DiscussionRouteSet(boards=["Shop"])
        )

    assert refused.value.code == ROUTE_PRIVATE


# --- closing ----------------------------------------------------------------------------------


def test_the_opener_closes_it_and_its_kind_is_kept(settings: Settings) -> None:
    w = private_world(settings)
    thread_id = str(open_private(w)["id"])

    with pytest.raises(Forbidden) as participant:
        w.discussions.close(CODEX, GLOBAL, discussion_id=thread_id)
    closed = w.discussions.close(OPENER, GLOBAL, discussion_id=thread_id)

    assert participant.value.code == "not_opener"
    assert (closed["state"], closed["closed_by_type"], closed["closed_by_silence"]) == (
        "closed",
        "key",
        False,
    )
    assert stored(w, thread_id).closed_by_actor_id == OPENER.actor_id


def test_a_person_closes_any_private_thread_but_not_a_question_they_did_not_ask(
    settings: Settings,
) -> None:
    w = private_world(settings)
    thread_id = str(open_private(w)["id"])

    closed = w.discussions.close(BO, GLOBAL, discussion_id=thread_id)
    with pytest.raises(Forbidden):
        w.discussions.close(BO, GLOBAL, discussion_id=w.question)

    assert (closed["state"], closed["closed_by_type"]) == ("closed", "person")
    reopened = w.discussions.reopen(OPENER, GLOBAL, discussion_id=thread_id)
    assert (reopened["state"], reopened["closed_by_type"]) == ("open", None)


# --- acceptance 2: seven days of silence ----------------------------------------------------------


def test_after_seven_days_of_silence_it_counts_as_closed_and_is_still_there(
    settings: Settings,
) -> None:
    w = private_world(settings)
    thread_id = str(open_private(w)["id"])
    w.clock.now = JUST_BEFORE
    assert w.discussions.get(GLOBAL, discussion_id=thread_id, reader=ADA)["state"] == "open"

    w.clock.now = SEVEN_DAYS_LATER
    entry = w.discussions.get(GLOBAL, discussion_id=thread_id, reader=ADA)

    assert (entry["state"], entry["status"]) == ("closed", "closed")
    assert entry["closed_by_silence"] is True
    assert (entry["closed_at"], entry["closed_by_type"]) == (SEVEN_DAYS_LATER, None)
    # Computed when read: nothing was written, and the thread is still listed everywhere.
    assert stored(w, thread_id).status == "open"
    rows = w.discussions.list(GLOBAL, DiscussionFilters(), limit=50, reader=ADA)
    listed = {str(row["id"]): row["state"] for row in rows}
    assert listed[thread_id] == "closed"
    (child,) = w.discussions.private_threads(GLOBAL, discussion_id=w.question, reader=ADA)
    assert (child["state"], child["closed_by_silence"]) == ("closed", True)
    # The question itself is open to everyone and never closes by silence.
    assert w.discussions.get(GLOBAL, discussion_id=w.question, reader=ADA)["state"] == "open"


def test_a_comment_after_the_silent_close_is_marked_and_the_thread_stays_closed(
    settings: Settings,
) -> None:
    w = private_world(settings)
    thread_id = str(open_private(w)["id"])
    w.clock.now = "2026-12-20T09:00:00Z"

    w.discussions.add_message(
        CODEX,
        GLOBAL,
        discussion_id=thread_id,
        payload=DiscussionMessageCreate(content="One more thing.", human_content="One more thing."),
    )

    late = messages_of(w, thread_id)[-1]
    assert (late.content, late.after_closed) == ("One more thing.", 1)
    row = stored(w, thread_id)
    assert (row.status, row.closed_at, row.closed_by_actor_id, row.closed_by_type) == (
        "closed",
        SEVEN_DAYS_LATER,
        None,
        None,
    )
    entry = w.discussions.get(GLOBAL, discussion_id=thread_id, reader=ADA)
    assert (entry["state"], entry["closed_by_silence"]) == ("closed", True)
    assert items(entry.get("messages"))[-1]["after_closed"] is True


def test_a_silent_thread_starts_no_round_and_its_opener_opens_it_again(
    settings: Settings,
) -> None:
    w = private_world(settings)
    thread_id = str(open_private(w)["id"])
    w.clock.now = SEVEN_DAYS_LATER

    with pytest.raises(Conflict):
        w.runs.start(OPENER, GLOBAL, discussion_id=thread_id, rounds=1)
    with pytest.raises(Conflict):
        w.discussions.close(OPENER, GLOBAL, discussion_id=thread_id)
    reopened = w.discussions.reopen(OPENER, GLOBAL, discussion_id=thread_id)

    assert (reopened["state"], reopened["status"]) == ("open", "discussing")
    assert stored(w, thread_id).last_activity_at == SEVEN_DAYS_LATER


def test_a_silent_thread_is_no_open_question_any_more(settings: Settings) -> None:
    w = private_world(settings)
    thread_id = str(open_private(w)["id"])

    def reasons() -> list[tuple[str, str]]:
        found = w.discussions.global_notices(CODEX)
        threads = [] if found is None else found["threads"]
        return [
            (t["discussion_id"], t["reason"]) for t in threads if t["discussion_id"] == thread_id
        ]

    assert reasons() == [(thread_id, "private_thread")]
    w.clock.now = SEVEN_DAYS_LATER
    assert reasons() == []


def test_the_silence_rule_reads_the_last_activity_and_leaves_other_threads_alone() -> None:
    private = discussion_row("p", status="discussing").__replace__(
        visibility="private", last_activity_at=NOW
    )
    assert SILENCE.days == 7
    assert silent_close(private, JUST_BEFORE) is None
    assert silent_close(private, SEVEN_DAYS_LATER) == SEVEN_DAYS_LATER
    assert effective(private, JUST_BEFORE) is private
    silent = effective(private, "2027-01-01T00:00:00Z")
    assert (silent.status, silent.closed_at, silent.closed_by_type) == (
        "closed",
        SEVEN_DAYS_LATER,
        None,
    )
    # An open thread, a closed one, a decided one and an unreadable time never close by silence.
    for thread in (
        private.__replace__(visibility="open"),
        private.__replace__(status="closed", closed_at=NOW),
        private.__replace__(status="approved"),
        private.__replace__(last_activity_at="not a time"),
    ):
        assert silent_close(thread, "2027-01-01T00:00:00Z") is None
        assert effective(thread, "2027-01-01T00:00:00Z") is thread
