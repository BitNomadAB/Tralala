import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useRef, useState } from "react";
import { useAnnounce } from "@/components/ui/useAnnounce";
import { api, newIdempotencyKey } from "@/lib/api";
import { activeMention, applyMention, matchingAgents, type MentionToken } from "@/lib/mentions";
import { keys } from "@/lib/queries";
import type { AgentDirectoryEntry, TicketRef } from "@/lib/types";

/**
 * The card's comment composer with @-mention suggestions, and the agent mention jobs it starts.
 * Called by the dialog, so an unsent comment lives as long as the dialog does. A posted comment is
 * announced; the focus stays in the emptied field for the next one.
 *
 * A comment is sent once: while it is on its way `submitComment` does nothing (`sending` holds the
 * button), and every send of the same text carries the same idempotency key, so a retry after a
 * lost answer is answered with the comment already written. A change of the text takes a new key.
 */
export function useCardComments({
  boardId,
  loopId,
  cardId,
  refresh,
  onError,
}: {
  boardId: string;
  loopId: string;
  cardId: string;
  refresh: () => void;
  onError: (error: unknown) => void;
}) {
  const queryClient = useQueryClient();
  const announce = useAnnounce();
  const ticket: TicketRef = { boardId, loopId, cardId };
  const agentsQuery = useQuery({
    queryKey: keys.agentDirectory,
    queryFn: () => api.listAgentDirectory(),
  });
  const mentionsQuery = useQuery({
    queryKey: keys.mentions(boardId, loopId, cardId),
    queryFn: () => api.listMentions(ticket),
  });
  const [comment, setComment] = useState("");
  const [mentionToken, setMentionToken] = useState<MentionToken | null>(null);
  const [mentionIndex, setMentionIndex] = useState(0);
  const commentField = useRef<HTMLTextAreaElement | null>(null);
  // The key of the text in the field, made at its first send; a second press in the same moment
  // finds `sendingNow` set before the button is rendered as held.
  const commentKey = useRef<string | null>(null);
  const sendingNow = useRef(false);

  const commentMutation = useMutation({
    mutationFn: ({ content, key }: { content: string; key: string }) =>
      api.addComment(ticket, content, key),
    onSuccess: () => {
      commentKey.current = null;
      setComment("");
      setMentionToken(null);
      announce("Comment posted");
      refresh();
    },
    onError,
    onSettled: () => {
      sendingNow.current = false;
    },
  });

  function submitComment(content: string) {
    if (sendingNow.current) return;
    sendingNow.current = true;
    commentKey.current ??= newIdempotencyKey();
    commentMutation.mutate({ content, key: commentKey.current });
  }

  const retryMentionMutation = useMutation({
    mutationFn: (jobId: string) => api.retryMention(ticket, jobId),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: keys.mentions(boardId, loopId, cardId) }),
    onError,
  });

  const suggestions = useMemo(
    () =>
      mentionToken ? matchingAgents(agentsQuery.data ?? [], mentionToken.query).slice(0, 6) : [],
    [mentionToken, agentsQuery.data],
  );

  function changeComment(value: string, caret: number) {
    if (value !== comment) commentKey.current = null;
    setComment(value);
    setMentionToken(activeMention(value, caret));
    setMentionIndex(0);
  }

  function chooseAgent(agent: AgentDirectoryEntry) {
    if (!mentionToken) return;
    const next = applyMention(comment, mentionToken, agent.name);
    commentKey.current = null;
    setComment(next.text);
    setMentionToken(null);
    setMentionIndex(0);
    requestAnimationFrame(() => {
      commentField.current?.focus();
      commentField.current?.setSelectionRange(next.caret, next.caret);
    });
  }

  return {
    mentions: mentionsQuery.data ?? [],
    retryMention: retryMentionMutation,
    comment,
    changeComment,
    closeSuggestions: () => {
      setMentionToken(null);
    },
    suggestions,
    mentionIndex,
    setMentionIndex,
    chooseAgent,
    commentField,
    submitComment,
    sending: commentMutation.isPending,
  };
}
