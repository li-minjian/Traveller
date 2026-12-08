import { Bot, LoaderCircle, Plus, SendHorizontal, TriangleAlert } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent, KeyboardEvent, ReactNode } from 'react';
import { ApiError, backend } from '../../api/client';
import type { AgentMessage, AgentStep, AgentTurn } from '../../api/client';
import { ProposalView } from './ProposalView';

export const agentConversationKey = 'traveller.agentConversationId';

/**
 * A turn runs in the background on the server; the page asks for it this
 * often. It gives up after `giveUpMs`, well past the server's own limit of
 * about two minutes (a lost turn is reported by the server before that).
 */
export const agentPolling = { intervalMs: 1000, giveUpMs: 5 * 60_000 };

/** Network failures in a row before the page stops asking for a turn. */
const POLL_FAILURES = 3;

type Pending = { text: string; since: number };

function wait(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const timer = window.setTimeout(resolve, ms);
    signal.addEventListener(
      'abort',
      () => {
        window.clearTimeout(timer);
        reject(signal.reason);
      },
      { once: true },
    );
  });
}

const EXAMPLES = [
  'Vom 17. bis 21. Dezember 2026 zu zweit von Berlin nach Lissabon, Budget 1500 €, Hotel nahe der Rua Augusta. '
    + 'Wir wohnen in der Florastraße 10, 13187 Berlin.',
  'Wie komme ich am 10. Dezember 2026 um 14 Uhr von der Rua Augusta 100 zum Flughafen Lissabon?',
  'Welche Sehenswürdigkeiten gibt es rund um die Alfama in Lissabon?',
];

function readConversationId(): string | null {
  try {
    return localStorage.getItem(agentConversationKey);
  } catch {
    return null;
  }
}

function storeConversationId(id: string | null) {
  try {
    if (id) localStorage.setItem(agentConversationKey, id);
    else localStorage.removeItem(agentConversationKey);
  } catch {
    // Without storage the conversation lasts as long as the page.
  }
}

function describe(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 'agent_unavailable')
      return `${error.message} Der geführte Modus ist davon nicht betroffen.`;
    if (error.code === 'conversation_busy')
      return 'Die vorige Nachricht wird noch bearbeitet. Bitte warte, bis die Antwort da ist.';
    return error.message;
  }
  return 'Etwas ist schiefgegangen. Der geführte Modus ist davon nicht betroffen.';
}

/** Why a turn failed; nothing of it was stored, so the message can be sent again. */
function describeFailure(turn: AgentTurn): string {
  const message = turn.error?.message ?? 'Bei der Planung ist ein Fehler aufgetreten.';
  return turn.error?.code === 'agent_unavailable' ? `${message} Der geführte Modus ist davon nicht betroffen.` : message;
}

/**
 * The agentic mode: one free request; the orchestrator (backend/agentic)
 * picks the specialist agents and tools, asks for what is missing in one go,
 * and answers with a proposal. Nothing is booked.
 */
export function AgentChat({ modeSwitch }: { modeSwitch?: ReactNode }) {
  const [conversationId, setConversationId] = useState<string | null>(readConversationId);
  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const [loading, setLoading] = useState(conversationId !== null);
  const [text, setText] = useState('');
  const [pending, setPending] = useState<Pending | null>(null);
  const [steps, setSteps] = useState<AgentStep[]>([]);
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const running = useRef<AbortController | null>(null);
  const log = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  // Reload the conversation of this browser, and follow a turn that is still running.
  const initialId = useRef(conversationId);
  useEffect(() => {
    const id = initialId.current;
    if (!id) return;
    const controller = new AbortController();
    backend
      .getAgentConversation(id, controller.signal)
      .then((conversation) => {
        setMessages(conversation.messages);
        if (conversation.running_turn) void resume(id, conversation.running_turn);
      })
      .catch((reason: unknown) => {
        if (controller.signal.aborted) return;
        if (reason instanceof ApiError && reason.status === 404) {
          storeConversationId(null);
          setConversationId(null);
        } else setError(describe(reason));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
    // `resume` only uses setters and refs; it runs once, for the stored conversation.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => () => running.current?.abort(), []);

  // A turn takes a while: show how long it runs.
  useEffect(() => {
    if (pending === null) return;
    const tick = () => setElapsed(Math.max(0, Math.round((Date.now() - pending.since) / 1000)));
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => window.clearInterval(timer);
  }, [pending]);

  useEffect(() => {
    const element = log.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [messages.length, pending, steps.length]);

  const proposals = useMemo(() => messages.filter((message) => message.proposal), [messages]);
  const shown =
    proposals.find((message) => message.id === selectedId) ?? proposals[proposals.length - 1] ?? null;

  /** Asks for the turn until it is no longer running; shows its steps meanwhile. */
  async function follow(id: string, started: AgentTurn, signal: AbortSignal): Promise<AgentTurn> {
    let turn = started;
    let failures = 0;
    const giveUp = Date.now() + agentPolling.giveUpMs;
    while (turn.status === 'running') {
      if (Date.now() > giveUp)
        throw new ApiError({
          kind: 'http', status: null, code: 'turn_timeout',
          message: 'Die Antwort dauert ungewöhnlich lange. Lade die Seite später neu, um sie zu sehen.',
        });
      await wait(agentPolling.intervalMs, signal);
      try {
        turn = await backend.getAgentTurn(id, turn.id, signal);
        failures = 0;
      } catch (reason) {
        // A short network outage: ask again; the turn goes on on the server.
        if (signal.aborted || !(reason instanceof ApiError) || reason.kind !== 'unreachable') throw reason;
        if (++failures >= POLL_FAILURES) throw reason;
        continue;
      }
      setSteps(turn.steps);
    }
    return turn;
  }

  /** Follows a turn to its end: its two messages, or why it failed. */
  async function track(id: string, turn: AgentTurn, since: number, controller: AbortController) {
    running.current = controller;
    setPending({ text: turn.text, since });
    setSteps(turn.steps);
    try {
      const finished = await follow(id, turn, controller.signal);
      if (finished.status === 'done' && finished.result) {
        const { user_message, reply } = finished.result;
        setMessages((current) => [...current, user_message, reply]);
        setSelectedId(null);
        setText('');
      } else setError(describeFailure(finished));
    } catch (reason) {
      if (!controller.signal.aborted) setError(describe(reason));
    } finally {
      if (running.current === controller) {
        running.current = null;
        setPending(null);
        setSteps([]);
      }
    }
  }

  async function resume(id: string, turn: AgentTurn) {
    const last = turn.steps[turn.steps.length - 1];
    await track(id, turn, Date.now() - (last?.ms ?? 0), new AbortController());
  }

  async function send(message: string) {
    const trimmed = message.trim();
    if (!trimmed || pending !== null) return;
    const since = Date.now();
    setPending({ text: trimmed, since });
    setSteps([]);
    setError(null);
    const controller = new AbortController();
    running.current = controller;
    let turn: AgentTurn;
    let id = conversationId;
    try {
      if (!id) {
        id = (await backend.createAgentConversation(controller.signal)).id;
        storeConversationId(id);
        setConversationId(id);
      }
      turn = await backend.sendAgentMessage(id, trimmed, controller.signal);
    } catch (reason) {
      if (running.current === controller) {
        running.current = null;
        setPending(null);
      }
      if (controller.signal.aborted) return;
      if (reason instanceof ApiError && reason.status === 404) {
        // The conversation is gone (e.g. another browser session): start a new one.
        storeConversationId(null);
        setConversationId(null);
        setError('Die Unterhaltung gibt es nicht mehr. Bitte sende die Nachricht noch einmal.');
      } else setError(describe(reason));
      return;
    }
    await track(id, turn, since, controller);
  }

  function restart() {
    // Stops following the turn; it still finishes on the server, in the old conversation.
    running.current?.abort();
    running.current = null;
    setPending(null);
    setSteps([]);
    storeConversationId(null);
    setConversationId(null);
    setMessages([]);
    setSelectedId(null);
    setError(null);
    setText('');
    input.current?.focus();
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void send(text);
  }

  function keyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      void send(text);
    }
  }

  return (
    <div className="h-dvh w-full overflow-hidden bg-canvas font-sans text-ink max-[1000px]:h-auto max-[1000px]:min-h-dvh max-[1000px]:overflow-visible">
      <div className="grid h-full min-h-0 grid-cols-[minmax(340px,40%)_minmax(0,1fr)] max-[1000px]:flex max-[1000px]:h-auto max-[1000px]:flex-col">
        <section
          className="flex h-full min-h-0 min-w-0 flex-col border-r border-line bg-paper max-[1000px]:h-[80dvh] max-[1000px]:min-h-[520px] max-[1000px]:border-r-0 max-[1000px]:border-b"
          aria-labelledby="agent-heading"
        >
          <div className="flex h-14 min-h-14 shrink-0 items-center gap-2 border-b border-[#e9efec] px-5">
            <h2
              id="agent-heading"
              className="min-w-0 truncate font-display text-[26px] leading-none font-semibold tracking-[-0.045em] text-ink"
            >
              Traveller
            </h2>
            {modeSwitch}
            <button
              type="button"
              className="ml-auto inline-flex h-8 items-center gap-1 rounded-md px-1.5 text-[10.5px] font-semibold whitespace-nowrap text-[#253b37] transition-colors hover:bg-tint disabled:opacity-50"
              onClick={restart}
              disabled={messages.length === 0 && !error}
            >
              <Plus size={13} />
              Neue Anfrage
            </button>
          </div>

          <div
            ref={log}
            role="log"
            aria-label="Agentischer Verlauf"
            aria-live="polite"
            className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-5 py-4"
          >
            {messages.length === 0 && !loading && pending === null && (
              <div className="grid gap-2 rounded-lg border border-line bg-white px-4 py-3 text-[12.5px] leading-relaxed text-[#203b35]">
                <p className="m-0 flex items-center gap-2 font-semibold text-forest-deep">
                  <Bot size={15} className="text-forest" aria-hidden="true" />
                  Agentischer Modus
                </p>
                <p className="m-0">
                  Beschreib deine Reise in eigenen Worten. Der Agent sucht Flüge, Unterkunft und Wege selbst und
                  fragt einmal gesammelt nach, wenn etwas fehlt. Er macht nur einen Vorschlag: Nichts wird gebucht.
                </p>
                <p className="m-0 text-[11.5px] font-semibold text-muted">Zum Beispiel:</p>
                <ul className="m-0 grid list-none gap-1.5 p-0">
                  {EXAMPLES.map((example) => (
                    <li key={example}>
                      <button
                        type="button"
                        className="w-full rounded-md border border-line bg-paper px-2.5 py-1.5 text-left text-[12px] text-[#253b37] transition-colors hover:border-forest-line hover:bg-tint"
                        onClick={() => {
                          setText(example);
                          input.current?.focus();
                        }}
                      >
                        {example}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {loading && <p className="m-0 text-[12px] text-muted">Unterhaltung wird geladen…</p>}
            {messages.map((message) =>
              message.role === 'user' ? (
                <p
                  key={message.id}
                  className="m-0 max-w-[85%] self-end rounded-lg bg-forest-deep px-3.5 py-2 text-[12.5px] leading-relaxed whitespace-pre-line text-white"
                >
                  {message.content}
                </p>
              ) : (
                <AssistantReply
                  key={message.id}
                  message={message}
                  shown={shown?.id === message.id}
                  onShow={() => setSelectedId(message.id)}
                />
              ),
            )}
            {pending !== null && (
              <>
                <p className="m-0 max-w-[85%] self-end rounded-lg bg-forest-deep px-3.5 py-2 text-[12.5px] leading-relaxed whitespace-pre-line text-white opacity-80">
                  {pending.text}
                </p>
                <div className="grid gap-1.5 text-[12px] text-muted" role="status">
                  <p className="m-0 flex items-center gap-2">
                    <LoaderCircle size={14} className="animate-spin text-forest" aria-hidden="true" />
                    Der Agent plant… {elapsed} s (bis zu etwa zwei Minuten)
                  </p>
                  {steps.length > 0 && (
                    <ol
                      aria-label="Schritte des Agenten"
                      className="m-0 ml-[6px] grid list-none gap-0.5 border-l border-line py-0.5 pl-3 text-[11.5px]"
                    >
                      {steps.map((step, index) => (
                        <li
                          key={`${step.ms}-${index}`}
                          className={index === steps.length - 1 ? 'font-semibold text-[#253b37]' : undefined}
                        >
                          {step.text}
                        </li>
                      ))}
                    </ol>
                  )}
                </div>
              </>
            )}
          </div>

          {error && (
            <p
              role="alert"
              className="mx-5 mb-2 flex items-start gap-2 rounded-md border border-[#f3d3a4] bg-[#fff8ec] px-3 py-2 text-[12px] text-[#7a4a06]"
            >
              <TriangleAlert size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
              {error}
            </p>
          )}

          <form className="flex shrink-0 items-end gap-2 border-t border-[#e9efec] px-5 py-3" onSubmit={submit}>
            <textarea
              ref={input}
              aria-label="Nachricht an den Agenten"
              rows={2}
              value={text}
              onChange={(event) => setText(event.target.value)}
              onKeyDown={keyDown}
              disabled={pending !== null}
              placeholder="Wohin, wann, mit wem, welches Budget?"
              className="min-h-[44px] flex-1 resize-none rounded-lg border border-line bg-white px-3 py-2 text-[12.5px] leading-snug text-ink outline-none focus:border-forest-line disabled:opacity-60"
            />
            <button
              type="submit"
              className="inline-flex h-10 items-center gap-1.5 rounded-lg bg-forest px-3.5 text-[12px] font-semibold text-white transition-colors hover:bg-forest-deep disabled:opacity-50"
              disabled={pending !== null || text.trim() === ''}
            >
              <SendHorizontal size={14} aria-hidden="true" />
              {pending !== null ? 'Plant…' : 'Senden'}
            </button>
          </form>
        </section>

        <section
          className="min-h-0 min-w-0 overflow-y-auto bg-canvas px-6 py-5 max-[1000px]:overflow-visible"
          aria-label="Vorschlag"
        >
          {shown?.proposal ? (
            <ProposalView proposal={shown.proposal} />
          ) : (
            <div className="grid h-full place-items-center text-center text-[12.5px] text-muted">
              <p className="m-0 max-w-sm">
                Hier erscheint der Vorschlag: Flüge, Unterkunft und Wege von Tür zu Tür, mit allem, was geschätzt,
                Demo-Daten oder nicht erreichbar war.
              </p>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

function AssistantReply({
  message,
  shown,
  onShow,
}: {
  message: AgentMessage;
  shown: boolean;
  onShow: () => void;
}) {
  return (
    <div className="grid max-w-full gap-2 rounded-lg border border-line bg-white px-4 py-3 text-[12.5px] leading-relaxed text-[#203b35] shadow-[0_1px_2px_rgb(0_21_26/0.03)]">
      {message.proposal ? (
        <>
          <p className="m-0 font-semibold text-ink">{message.proposal.title}</p>
          <p className="m-0">{message.proposal.summary}</p>
          <button
            type="button"
            className="justify-self-start rounded-full px-2 py-0.5 text-[11.5px] font-semibold text-forest hover:bg-forest-soft disabled:text-muted disabled:hover:bg-transparent"
            onClick={onShow}
            disabled={shown}
          >
            {shown ? 'Wird angezeigt' : 'Diesen Vorschlag anzeigen'}
          </button>
        </>
      ) : (
        <p className="m-0 whitespace-pre-line">{message.content}</p>
      )}
    </div>
  );
}
