import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/features/auth/useAuth";
import { answered } from "@/lib/answered";
import { api } from "@/lib/api";
import { keys, useAskableAgents, useBoardPeople } from "@/lib/queries";
import type { Discussion } from "@/lib/types";
import {
  agentCandidates,
  keyCandidates,
  personCandidates,
  privateThreadRequest,
  type Candidate,
} from "./privateThreadRules";

/** One group of candidates as the dialog shows it: the candidates, or why they could not come. */
export interface CandidateGroup {
  candidates: Candidate[];
  error: unknown;
}

/**
 * Whom "Open a private thread" offers, read while `open`: the agents a person may ask on the
 * board and its enabled people (`GET /boards/{id}/actors`, any signed-in person), and the keys
 * that have written in the question with the person's own live keys (`GET /credentials/mine`; a
 * person cannot read the names of anyone else's keys). `loaded` once every list has answered.
 */
export function usePrivateCandidates(boardId: string, question: Discussion, open: boolean) {
  const { actor } = useAuth();
  const agents = useAskableAgents(boardId, open);
  const people = useBoardPeople(open ? boardId : "");
  const mine = useQuery({
    queryKey: [...keys.credentials, "mine"],
    queryFn: () => api.listMyCredentials(),
    enabled: open,
  });
  // A key that had expired when the keys were read is left out.
  const keysFound = keyCandidates(question, mine.data ?? [], mine.dataUpdatedAt);
  const groups: Record<Candidate["kind"], CandidateGroup> = {
    agent: { candidates: agentCandidates(agents.data ?? []), error: agents.error },
    person: {
      candidates: personCandidates(people.data ?? [], actor?.id ?? null),
      error: people.error,
    },
    key: { candidates: keysFound, error: mine.error },
  };
  return { groups, loaded: answered(agents, people, mine) };
}

export interface PrivateThreadDraft {
  title: string;
  question: string;
  chosen: readonly Candidate[];
}

/**
 * "Open private thread": opens the thread out of the question; the question (whose detail lists
 * its private threads), the board's lists and the inbox are read again, and `onCreated` gets the
 * new thread's id to open it. A refusal leaves the dialog open with the error.
 */
export function useOpenPrivateThread(
  boardId: string,
  questionId: string,
  onCreated: (id: string) => void,
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ title, question, chosen }: PrivateThreadDraft) =>
      api.createPrivateThread(boardId, questionId, privateThreadRequest(title, question, chosen)),
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: keys.discussion(boardId, questionId) });
      void queryClient.invalidateQueries({ queryKey: keys.discussions(boardId) });
      void queryClient.invalidateQueries({ queryKey: keys.discussionInbox });
      onCreated(created.id);
    },
  });
}
