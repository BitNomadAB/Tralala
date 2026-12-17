import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useAnnounce } from "@/components/ui/useAnnounce";
import { useToast } from "@/components/ui/useToast";
import { api } from "@/lib/api";
import { describeError } from "@/lib/describeError";
import type { DiscussionRunAction } from "@/lib/types";
import { talkStartedNotice } from "./discussionNotices";
import { controlledText, type TalkRequest } from "./discussionRules";

/** One round, as "Ask again" starts it, or the rounds "Let them talk it out" asks for. */
type StartRequest = { rounds: 1; background: true } | TalkRequest;

/**
 * The runs of one discussion as a person starts and steers them: one round after a reply, "Let
 * them talk it out" with its dialog, and Pause, Resume and Stop on the run under way. Every call
 * refreshes the thread; the view tells what happened from the thread and its events.
 */
export function useDiscussionRuns(boardId: string, discussionId: string, refresh: () => void) {
  const toast = useToast();
  const announce = useAnnounce();
  const [talkOpen, setTalkOpen] = useState(false);

  const start = useMutation({
    mutationFn: (input: StartRequest) => api.startDiscussion(boardId, discussionId, input),
    onSuccess: (_summary, input) => {
      setTalkOpen(false);
      refresh();
      // The round a reply asks for is confirmed by "Reply sent"; a talk says it started.
      if ("autonomous" in input) announce(talkStartedNotice(input.rounds));
    },
    onError: (error, input) => {
      refresh();
      toast.push({
        title: "autonomous" in input ? "Could not start the run" : "Could not start the round",
        description: describeError(error, undefined),
        variant: "error",
      });
    },
  });

  const control = useMutation({
    mutationFn: (input: { runId: string; action: DiscussionRunAction }) =>
      api.controlDiscussionRun({ boardId, discussionId }, input.runId, input.action),
    onSuccess: (_summary, input) => {
      refresh();
      toast.push({ title: controlledText(input.action), variant: "success" });
    },
    onError: (error) => {
      refresh();
      toast.push({
        title: "Could not change the run",
        description: describeError(error, undefined),
        variant: "error",
      });
    },
  });

  return {
    talkOpen,
    setTalkOpen,
    /** One round, for a reply the server does not answer by itself. */
    askRound: () => {
      start.mutate({ rounds: 1, background: true });
    },
    talk: (request: TalkRequest) => {
      start.mutate(request);
    },
    starting: start.isPending,
    control: (runId: string, action: DiscussionRunAction) => {
      control.mutate({ runId, action });
    },
    controlling: control.isPending,
  };
}

export type DiscussionRuns = ReturnType<typeof useDiscussionRuns>;
