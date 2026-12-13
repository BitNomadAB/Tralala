import { ChevronRight, Copy, Laptop } from "lucide-react";
import { claudeCodeCommand, MCP_LEGACY_REVISION, MCP_REVISION } from "@/lib/agentAccess";

/** The placeholder is the installation's own address, so the guide carries no host of its own. */
const PLACEHOLDER_ORIGIN = "https://<Your URL>";
const PLACEHOLDER_TOKEN = "<your-token>";

/** A block to paste; a long line scrolls sideways, so it takes focus for a keyboard to scroll it. */
function Code({ children }: { children: string }) {
  return (
    <pre
      role="group"
      aria-label="Code block"
      tabIndex={0}
      className="mt-1 overflow-x-auto rounded-md border border-[var(--border)] bg-[var(--surface)] p-2 font-mono text-xs leading-relaxed"
    >
      <code>{children}</code>
    </pre>
  );
}

function Mono({ children }: { children: string }) {
  return <span className="font-mono">{children}</span>;
}

/**
 * What connects any other MCP client: the three values are the standard's, while the file and the
 * field names they go into are each client's own, so the guide names the values and no format.
 */
function AnyOtherClient({ header }: { header: string }) {
  return (
    <div className="mt-2 rounded-md border border-[var(--border)] p-2">
      <p className="font-medium text-[var(--foreground)]">Any other MCP client</p>
      <ul className="mt-1 flex list-disc flex-col gap-0.5 pl-4">
        <li>
          Address: <Mono>{`${PLACEHOLDER_ORIGIN}/mcp`}</Mono>
        </li>
        <li>Transport: Streamable HTTP</li>
        <li>
          Header: <Mono>{header}</Mono>
        </li>
      </ul>
      <p className="mt-1">
        The file and the field names these go into are the client&apos;s own, so follow its
        documentation for a remote (HTTP) MCP server with a custom header. Tralala has no OAuth
        sign-in to turn on: the header is all it needs. An AI client that reads{" "}
        <Mono>{"<Your URL>/llms.txt"}</Mono> is told the same.
      </p>
    </div>
  );
}

/**
 * The five steps between "I have a key" and "my agent is working".
 *
 * Deliberately short and self-contained: the person reading it is at their own machine, not in the
 * Tralala UI, so it names the exact command to run and what a failure looks like. `/mcp` speaks
 * two MCP revisions on one address, so the agent needs no setting for either; the command is
 * Claude Code's, Codex is named with where its configuration lives, any other client gets the three
 * values every MCP client takes, and the copy button copies the command exactly as it is shown.
 */
export function AgentAccessGuide({
  token,
  onCopy,
}: {
  token?: string | undefined;
  onCopy?: (command: string) => void;
}) {
  const command = claudeCodeCommand(PLACEHOLDER_ORIGIN, token ?? PLACEHOLDER_TOKEN);
  return (
    <details className="group rounded-lg border border-[var(--border)] bg-[var(--surface-raised)] p-3 text-xs">
      {/* A flex summary loses the browser's own triangle, so it draws one that turns when open. */}
      <summary className="flex cursor-pointer items-center gap-1.5 font-medium [&::-webkit-details-marker]:hidden">
        <ChevronRight
          size={13}
          aria-hidden="true"
          className="shrink-0 group-open:rotate-90 motion-safe:transition-transform"
        />
        <Laptop size={13} aria-hidden="true" /> How do I connect my computer?
      </summary>

      <div className="mt-2 flex flex-col gap-3 text-[var(--muted-foreground)]">
        <ol className="flex list-decimal flex-col gap-2 pl-4">
          <li>
            <strong className="text-[var(--foreground)]">Create the key for this machine.</strong>{" "}
            Press <em>New access key</em> above and name it after the machine — &quot;laptop
            work&quot;, &quot;home desktop&quot;. All available permissions start selected. Keep
            only the scopes the agent needs. Use <em>Deselect all</em> to start over or{" "}
            <em>Select all</em> to restore the selection. For read access keep{" "}
            <Mono>boards:read</Mono>, <Mono>cards:read</Mono>, <Mono>loops:read</Mono> to look
            around. Add <Mono>cards:write</Mono>, <Mono>comments:write</Mono> to track Tickets, and{" "}
            <Mono>loops:write</Mono>, <Mono>loops:generate</Mono> to start Loops and analyses. Only
            confirm <em>Decide in the editor</em> if you trust the holder to act in your name. On
            Fasttrack boards this also allows eligible decisions in chat.
          </li>
          <li>
            <strong className="text-[var(--foreground)]">Copy the token.</strong> It is shown once;
            the server keeps only a hash. Treat it like a password and never commit it to a
            repository.
          </li>
          <li>
            <strong className="text-[var(--foreground)]">Add Tralala to Claude Code.</strong>{" "}
            Tralala speaks MCP {MCP_REVISION} and the older {MCP_LEGACY_REVISION} of the Model
            Context Protocol on the same address, so an agent that speaks either connects. In the
            folder of the project you will work on, run this command with{" "}
            <Mono>{PLACEHOLDER_ORIGIN}</Mono> replaced by the address you use to open Tralala
            {token ? null : (
              <>
                {" "}
                and <Mono>{PLACEHOLDER_TOKEN}</Mono> by the token
              </>
            )}
            :<Code>{command}</Code>
            {onCopy ? (
              <button
                type="button"
                onClick={() => onCopy(command)}
                className="mt-1 inline-flex items-center gap-1.5 rounded-lg border border-[var(--border)] px-2 py-1 text-xs hover:bg-[var(--surface)]"
              >
                <Copy size={12} /> Copy this command
              </button>
            ) : null}
            <p className="mt-2 text-xs">
              Claude Code keeps the server for that folder; start a new session there. Codex takes
              the same address in <Mono>~/.codex/config.toml</Mono>, with the token in an
              environment variable; any other client takes the three values below.
            </p>
            <AnyOtherClient header={`Authorization: Bearer ${token ?? PLACEHOLDER_TOKEN}`} />
          </li>
          <li>
            <strong className="text-[var(--foreground)]">Check that it works.</strong>{" "}
            <Mono>claude mcp list</Mono> shows <Mono>tralala</Mono> as connected, and when you ask
            Claude to call Tralala&apos;s <Mono>whoami</Mono>, it answers with your key&apos;s name.
            When it does not connect: <Mono>401</Mono> means the token is wrong, revoked or expired;{" "}
            <Mono>400</Mono> with <Mono>-32022</Mono> means the client named an MCP version that
            Tralala does not speak; <Mono>403</Mono> means the request carried an{" "}
            <Mono>Origin</Mono> header that Tralala does not trust. A missing scope stops no
            connection: the agent does not see the tools that scope opens, and a call to one comes
            back with the error <Mono>Missing required scope: …</Mono> in its answer, not with a{" "}
            <Mono>403</Mono>. An administrator can edit an active key under <em>Permissions</em>.
            Changes apply on the next request. Refresh <Mono>tools/list</Mono> or reconnect if the
            client still shows the previous tools.
          </li>
          <li>
            <strong className="text-[var(--foreground)]">Watch &quot;last used&quot; here.</strong>{" "}
            It updates on every call, so you can see that it is your machine connecting and nobody
            else. Revoke the key when the work is finished; disabling your account stops it too.
          </li>
        </ol>
        <p className="text-xs italic">
          The endpoint is <Mono>{"<Your URL>/mcp"}</Mono> and speaks MCP {MCP_REVISION} and{" "}
          {MCP_LEGACY_REVISION}; <Mono>{"<Your URL>/llms.txt"}</Mono> says in plain text how a
          client connects and links the description of every tool. Agent usage, in Tralala&apos;s
          documentation, says how to connect Claude Code, Codex and any other MCP client, and what
          to try when one does not connect.
        </p>
      </div>
    </details>
  );
}
