"""A discussion gets the board's reference material that was current when its thread was opened, in
every round, whatever is approved later; a thread on a Ticket also names the board."""

from __future__ import annotations

from app.core.context import ActorContext
from app.schemas.discussions import DiscussionCreate
from app.services.board_reference import MATERIAL_HEADER, BoardReferenceService
from app.services.orchestrator_round import RoundOutcome
from tests.unit.fakes.board import BOARD_ID, FakeBoardChecks
from tests.unit.fakes.registry import agent_row
from tests.unit.test_discussion_services import ADA, CARD, World, answer, run_row, world

GUIDANCE = "Answer in two sentences."
PERSON = ActorContext(
    actor_id="actor-1",
    actor_type="user",
    actor_name="Ada",
    scopes=frozenset({"boards:read", "boards:write"}),
)
KEY = ActorContext(
    actor_id="agent-key",
    actor_type="agent",
    actor_name="Worker",
    scopes=frozenset({"boards:read", "boards:write"}),
)


class Ids:
    def __init__(self) -> None:
        self.issued = 0

    def __call__(self) -> str:
        self.issued += 1
        return f"ref-{self.issued}"


def reference(w: World) -> BoardReferenceService:
    return BoardReferenceService(FakeBoardChecks(), w.store, new_id=Ids())


def opened(w: World, *, card_id: str | None = CARD) -> str:
    """A thread opened by a person with the agent alpha, on the Ticket or on the board."""
    w.registry.agents["alpha"] = agent_row("alpha", name="Alpha")
    payload = DiscussionCreate(
        card_id=card_id,
        title=None if card_id else "Pick a licence",
        goal="Decide it.",
        participant_ids=["alpha"],
    )
    return str(w.discussions.create(ADA, BOARD_ID, payload)["id"])


def round_in(w: World, thread_id: str, number: int) -> RoundOutcome:
    run_id = f"run-{thread_id}"
    if run_id not in w.state.runs:
        w.state.runs[run_id] = run_row(run_id).__replace__(discussion_id=thread_id)
    w.agents.scripts.setdefault("alpha", []).append(answer(f"Answer {number}."))
    return w.engine.run_round(
        BOARD_ID, discussion_id=thread_id, run_id=run_id, round_number=number, token_budget=None
    )


def prompts(w: World) -> list[str]:
    return [messages[0]["content"] for messages in w.agents.prompts]


def test_a_ticket_thread_has_the_material_in_every_round() -> None:
    w = world()
    reference(w).write(PERSON, BOARD_ID, GUIDANCE)
    thread_id = opened(w)
    round_in(w, thread_id, 1)
    round_in(w, thread_id, 2)
    asked = prompts(w)
    assert len(asked) == 2
    for prompt in asked:
        assert MATERIAL_HEADER in prompt and GUIDANCE in prompt
        # After what the thread is about, before its goal.
        assert prompt.index("Ticket:") < prompt.index(GUIDANCE) < prompt.index("Discussion goal:")


def test_a_board_thread_has_the_material_too() -> None:
    w = world()
    reference(w).write(PERSON, BOARD_ID, GUIDANCE)
    thread_id = opened(w, card_id=None)
    round_in(w, thread_id, 1)
    (prompt,) = prompts(w)
    assert "Discussion on the board, not on a Ticket: Pick a licence" in prompt
    assert GUIDANCE in prompt


def test_a_revision_approved_after_the_thread_opened_does_not_change_its_prompt() -> None:
    w = world()
    service = reference(w)
    service.write(PERSON, BOARD_ID, GUIDANCE)
    thread_id = opened(w)
    proposal = service.write(KEY, BOARD_ID, "Answer at length.")["written"]
    service.approve(PERSON, BOARD_ID, revision_id=proposal["id"])
    round_in(w, thread_id, 1)
    (prompt,) = prompts(w)
    assert GUIDANCE in prompt
    assert "Answer at length." not in prompt
    # A thread opened now gets the approved text.
    later = opened(w)
    round_in(w, later, 1)
    assert "Answer at length." in prompts(w)[-1]


def test_a_thread_opened_without_material_stays_without_it() -> None:
    w = world()
    thread_id = opened(w)
    reference(w).write(PERSON, BOARD_ID, GUIDANCE)
    round_in(w, thread_id, 1)
    (prompt,) = prompts(w)
    assert MATERIAL_HEADER not in prompt and GUIDANCE not in prompt
    assert w.state.discussion_reference == {}


def test_a_ticket_threads_prompt_names_the_board_and_its_description() -> None:
    w = world()
    board = w.registry.boards[BOARD_ID]
    w.registry.boards[BOARD_ID] = board.__replace__(description="The shop's checkout.")
    thread_id = opened(w)
    round_in(w, thread_id, 1)
    (prompt,) = prompts(w)
    assert prompt.startswith(
        "Board: Board\nBoard description:\nThe shop's checkout.\nLoop: "
    )
    assert "Ticket: " in prompt
