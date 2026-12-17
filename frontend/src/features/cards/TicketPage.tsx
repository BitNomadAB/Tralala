import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { usePageTitle } from "@/app/usePageTitle";
import { Breadcrumb, CRUMB_LINK } from "@/components/ui/breadcrumb";
import { QuietPlaceholder, SkeletonCrumbs } from "@/components/ui/placeholder";
import { answered } from "@/lib/answered";
import { api } from "@/lib/api";
import { keys, useBoard, useLoop, useReadiness } from "@/lib/queries";
import { loopPagePath, phaseText } from "./ticketRules";
import { TicketView } from "./TicketView";

/**
 * A Ticket on its own page (`/boards/:boardId/loops/:loopId/tickets/:cardId`), a URL that can be
 * sent: the breadcrumb Board / Loop / Phase / key, "Back to the board", and the same view the
 * dialog over the Kanban shows. The crumbs come at once when every name they show has come (the
 * Phase's name is the plan's), and until then their place holds placeholders, silent ones: the
 * Ticket's own placeholder says what loads.
 */
export function TicketPage() {
  const { boardId = "", loopId = "", cardId = "" } = useParams();
  const navigate = useNavigate();
  const board = useBoard(boardId);
  const loop = useLoop(boardId, loopId);
  const readiness = useReadiness(boardId, loopId);
  // The view reads the same query, so this costs no second request.
  const card = useQuery({
    queryKey: keys.card(boardId, loopId, cardId),
    queryFn: () => api.getCard({ boardId, loopId, cardId }),
  });
  usePageTitle({
    page: "ticket",
    ticketKey: card.data?.ticket_key,
    ticket: card.data?.title,
    loop: loop.data?.name,
  });
  const loopPath = loopPagePath(boardId, loopId);
  const named = answered(board, loop, card, readiness);
  const phase = card.data ? phaseText(card.data, readiness.data) : null;

  const crumbs = named
    ? [
        <Link key="board" to={`/boards/${encodeURIComponent(boardId)}`} className={CRUMB_LINK}>
          <span className="font-semibold text-[var(--foreground)]">
            {board.data?.name ?? "Board"}
          </span>
        </Link>,
        <Link key="loop" to={loopPath} className={CRUMB_LINK}>
          {loop.data ? `${loop.data.key} ${loop.data.name}` : "Loop"}
        </Link>,
        ...(phase ? [<span key="phase">{phase}</span>] : []),
        <span key="here" aria-current="page" className="font-medium text-[var(--foreground)]">
          {card.data?.ticket_key ?? card.data?.title ?? "Ticket"}
        </span>,
      ]
    : [<NamesPending key="pending" />];

  return (
    <div className="flex flex-col gap-4">
      <Breadcrumb
        crumbs={crumbs}
        trailing={
          <Link to={loopPath} className={`inline-flex items-center gap-1.5 ${CRUMB_LINK}`}>
            <ArrowLeft size={15} aria-hidden="true" /> Back to the board
          </Link>
        }
      />
      <article className="mx-auto w-full max-w-[1180px]">
        {/* Keyed on the Ticket: the route keeps this page for another Ticket, its drafts must go. */}
        <TicketView
          key={cardId}
          boardId={boardId}
          loopId={loopId}
          cardId={cardId}
          host="page"
          onClose={() => void navigate(loopPath)}
        />
      </article>
    </div>
  );
}

/** The crumbs' place while their names load: Board / Loop / Phase / key. */
function NamesPending() {
  return (
    <QuietPlaceholder>
      <SkeletonCrumbs count={4} />
    </QuietPlaceholder>
  );
}
