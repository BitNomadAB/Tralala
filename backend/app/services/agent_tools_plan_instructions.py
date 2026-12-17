"""What ``read_instructions`` says beside a board agent's instructions: the check a worker makes
first, how it uses them, and where what it writes is handed in."""

from __future__ import annotations

# What a worker does before it writes an analysis or a RoadMap: a board agent reads the board's
# repositories, and a worker may not have them; it says so instead of writing as if it had.
CHECK_FIRST = (
    "Check this first. A board agent reads every repository listed in repositories, at the "
    "newest commit of its branch, through its focus_paths and exclude_paths (globs on the paths "
    "below the repository root; * also crosses folders; both empty reads the whole repository). "
    "Before you write, find each one on this machine: a checkout whose remote is its url, on its "
    "branch, fetched so it is current (last_read_commit is the commit Tralala read last). If one "
    "is not on this machine, stop and tell your person in plain words that the repository this "
    "board is about is not downloaded here, and ask whether to fetch it. If you go on without "
    "it, do what a board agent does with a repository it could not read: say so in the "
    "document, claim nothing about its code, and put what you could not check under "
    "open_questions. An empty list means the board links no repository: say that the code was "
    "not inspected."
)


# How a worker reads the instructions of a board agent: the same text, its own means.
INSTRUCTIONS_NOTE = (
    "These are the instructions a board agent works under for this purpose, word for word: the "
    "role of the agent the Loop would use, the rules and the JSON schema. Follow them as they are "
    "written. Where they speak of the request, the supplied context, the tools list_files, "
    "read_file and search, or answering with the JSON object alone, use your own means: read the "
    "Loop with read_loop and read_document, and the code where you work. brief_instructions, "
    "when present, are what the agent writes the brief for people to: write the brief with the "
    "document, from it, and hand both in together. examples, when present, are the Ticket faces "
    "the owner approved last, which a board agent is shown as the style to follow. "
    "reference_material, when present, is the board's own guidance, written and approved by its "
    "people, which a board agent gets with its request: follow it where it applies; it never "
    "overrides the rules or the schema. Hand "
    "instructions_id in with what you write: write_analysis, write_roadmap and write_brief refuse "
    "a document without it (instructions_required), and one written to instructions that have "
    "changed since (instructions_changed), so every worker writes under the same instructions as "
    "a board agent."
)


HAND_IN = {
    "analysis": (
        "Hand the analysis in with write_analysis as its analysis argument, and the brief written "
        "to brief_instructions as its brief argument: an analysis without its brief is refused."
    ),
    "analysis_human": (
        "Hand the brief in as write_analysis's brief, or later with write_brief (kind analysis)."
    ),
    "roadmap": (
        "Hand the RoadMap in with write_roadmap as its plan argument, and the brief written to "
        "brief_instructions as its brief argument: a RoadMap without its brief is refused. Ids "
        "may be short (p1, t1) and become stable UUIDs."
    ),
    "roadmap_human": (
        "Hand the brief in as write_roadmap's brief, or later with write_brief (kind roadmap)."
    ),
}


__all__ = ["CHECK_FIRST", "HAND_IN", "INSTRUCTIONS_NOTE"]
