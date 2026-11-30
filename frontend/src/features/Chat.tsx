import {
  ArrowUp,
  Check,
  PanelLeft,
  Plus,
  RefreshCw,
  Share2,
} from 'lucide-react';
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router';
import { ApiError, backend } from '../api/client';
import type {
  ChatMessage,
  ChatTurn,
  TripFieldsInput,
  TripState,
  TripStateResponse,
} from '../api/client';
import { Results } from './chat/Results';
import { ItineraryPanel } from './chat/ItineraryPanel';
import { MapPanel } from './chat/MapPanel';
import { TripDetailsDialog } from './chat/TripDetailsDialog';
import { demoItinerary } from './chat/itinerary';
import type { Itinerary } from './chat/itinerary';
import { formatTripDates, tripBudgetTotal } from './chat/format';
import { emptyTripState, requiredFields } from './chat/tripDraft';

/**
 * Planning workspace: two-panel layout from the "Trip Planning" Figma frame.
 *   Left   – AI conversation (360px)
 *   Centre – selected day of the itinerary + day timeline
 *   Right  – interactive map and cost overview
 *
 * The session, message history and trip state come from the same `/api/v1`
 * endpoints the status page uses. The chat handles free text and the trip
 * details dialog sends structured `fields` through the message endpoint.
 */

const chatSessionKey = 'traveller.chatSessionId';

function readSessionId() {
  try {
    return localStorage.getItem(chatSessionKey) ?? '';
  } catch {
    return '';
  }
}

function storeSessionId(id: string) {
  try {
    localStorage.setItem(chatSessionKey, id);
  } catch {
    // The chat keeps working when storage is disabled.
  }
}

/** Title like "Chat 2026-11-15 18:30" in local time. */
function sessionTitle(now = new Date()) {
  const two = (value: number) => String(value).padStart(2, '0');
  const date = `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
  return `Chat ${date} ${two(now.getHours())}:${two(now.getMinutes())}`;
}

async function loadHistory(sessionId: string, signal: AbortSignal) {
  const messages: ChatMessage[] = [];
  for (let page = 1; ; page += 1) {
    const result = await backend.listMessages(sessionId, page, signal);
    messages.push(...result.results);
    if (!result.next || result.results.length === 0) return messages;
  }
}

/** What the server knows about the trip. */
type Trip = { state: TripState; missingFields: string[] };

const emptyTrip: Trip = {
  state: emptyTripState,
  missingFields: requiredFields,
};

/** Fields an older backend does not send yet count as unknown. */
function toTrip(response: TripStateResponse): Trip {
  return {
    state: { ...emptyTripState, ...response.trip_state },
    missingFields: response.missing_fields,
  };
}

async function loadTrip(sessionId: string, signal: AbortSignal) {
  try {
    return toTrip(await backend.getTripState(sessionId, signal));
  } catch (reason) {
    // Without the trip state the panel starts empty and fills with the first
    // turn; a missing session shows up when the history is loaded.
    if (reason instanceof ApiError && reason.status === 404) return emptyTrip;
    throw reason;
  }
}

/** Every text inside a (possibly nested) field error object. */
function errorTexts(value: unknown): string[] {
  if (typeof value === 'string') return [value];
  if (Array.isArray(value)) return value.flatMap(errorTexts);
  if (typeof value === 'object' && value !== null)
    return Object.values(value).flatMap(errorTexts);
  return [];
}

function describeError(error: unknown) {
  if (!(error instanceof ApiError))
    return 'Something unexpected went wrong. Please try again.';
  if (error.kind === 'unreachable')
    return 'The backend is not reachable. Check that the Django server is running.';
  if (error.kind === 'unavailable')
    return 'The language model or planner is temporarily unavailable. Please try again in a moment.';
  if (error.status === 404)
    return 'This conversation no longer exists. Start a new conversation.';
  const details = errorTexts(error.fields).join(' ');
  return details ? `${error.message} ${details}` : error.message;
}

type Start = { fresh: boolean };
/** The running chat request. */
type Pending = { text: string };

/** Suggestion chips shown above the input. */
type SuggestionGroup = {
  question: string;
  options: string[];
};

const durationSuggestions: SuggestionGroup = {
  question: 'How long is your weekend in Barcelona?',
  options: ['2 days', '3 days', '4 days'],
};

const vibeSuggestions: SuggestionGroup = {
  question: 'What vibe do you want most?',
  options: [
    'Gaudí and architecture',
    'Food and tapas',
    'Beaches and waterfront',
    'Nightlife',
    'Museums and culture',
    'Day trip outside the city',
  ],
};

const suggestions = [
  ...durationSuggestions.options.map((label) => ({
    label,
    title: durationSuggestions.question,
  })),
  ...vibeSuggestions.options.map((label) => ({
    label,
    title: vibeSuggestions.question,
  })),
];

const welcomeMessage =
  demoItinerary.days[0]?.summary ??
  'Tell me where you want to go and what you enjoy, and I will build the days around it.';

export function ChatPage() {
  const inputId = useId();
  const list = useRef<HTMLDivElement>(null);
  const previousMessageCount = useRef(0);
  const [start, setStart] = useState<Start>({ fresh: false });
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [trip, setTrip] = useState<Trip>(emptyTrip);
  const [text, setText] = useState('');
  const [pending, setPending] = useState<Pending | null>(null);
  const [error, setError] = useState<string | null>(null);

  /** Itinerary state – starts with demo data for visual design. */
  const [itinerary, setItinerary] = useState<Itinerary>(demoItinerary);
  const [selectedDayNumber, setSelectedDayNumber] = useState(
    demoItinerary.days[0]?.dayNumber ?? 1,
  );
  /** Hover previews a stop; clicking keeps it selected. */
  const [hoveredStepId, setHoveredStepId] = useState<string | null>(null);
  const [selectedStepId, setSelectedStepId] = useState<string | null>(
    demoItinerary.days[0]?.steps[0]?.id ?? null,
  );
  const [menuOpen, setMenuOpen] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [tripSaved, setTripSaved] = useState(false);
  const [detailsBusy, setDetailsBusy] = useState(false);
  const [detailsError, setDetailsError] = useState<string | null>(null);

  // Keep the current itinerary days readable inside stable callbacks.
  const daysRef = useRef(itinerary.days);
  useEffect(() => {
    daysRef.current = itinerary.days;
  }, [itinerary.days]);

  // Open the conversation: reuse the remembered session or create a new one.
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    function show(id: string, history: ChatMessage[], loaded: Trip) {
      setMessages(history);
      setTrip(loaded);
      setSessionId(id);
    }

    async function open() {
      const stored = start.fresh ? '' : readSessionId();
      if (stored) {
        try {
          const [history, loaded] = await Promise.all([
            loadHistory(stored, signal),
            loadTrip(stored, signal),
          ]);
          show(stored, history, loaded);
          return;
        } catch (reason) {
          // A session that no longer exists is replaced by a fresh one.
          if (!(reason instanceof ApiError && reason.status === 404))
            throw reason;
        }
      }
      const created = await backend.createPlanningSession(
        sessionTitle(),
        signal,
      );
      storeSessionId(created.id);
      show(created.id, [], await loadTrip(created.id, signal));
    }

    open().catch((reason: unknown) => {
      if (!signal.aborted) setError(describeError(reason));
    });
    return () => controller.abort();
  }, [start]);

  // Keep the newest message in view, but leave the initial briefing at the top.
  useEffect(() => {
    const changed =
      messages.length !== previousMessageCount.current ||
      pending !== null ||
      error !== null;
    previousMessageCount.current = messages.length;
    if (!changed) return;
    const element = list.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [messages, pending, error]);

  // Closing the header menu when the user clicks elsewhere.
  useEffect(() => {
    if (!menuOpen) return;
    const onDown = (event: MouseEvent) => {
      const target = event.target;
      if (target instanceof Element && !target.closest('[data-chat-menu]'))
        setMenuOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [menuOpen]);

  // The selected stop may live in a day that was just made visible.
  useEffect(() => {
    if (!selectedStepId) return;
    const frame = requestAnimationFrame(() => {
      const card = document.querySelector<HTMLElement>(
        `[data-step-id="${selectedStepId}"]`,
      );
      card?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
    });
    return () => cancelAnimationFrame(frame);
  }, [selectedStepId, selectedDayNumber]);

  function restart(fresh: boolean) {
    setSessionId(null);
    setError(null);
    setDetailsError(null);
    setDetailsOpen(false);
    setMenuOpen(false);
    if (fresh) {
      setMessages([]);
      setTrip(emptyTrip);
      setSelectedDayNumber(demoItinerary.days[0]?.dayNumber ?? 1);
      setSelectedStepId(demoItinerary.days[0]?.steps[0]?.id ?? null);
      setHoveredStepId(null);
      setTripSaved(false);
    }
    setStart({ fresh });
  }

  /** Shows the reply and syncs the trip state used by the preference chips. */
  function adopt(turn: ChatTurn) {
    setMessages((current) => [
      ...current,
      ...(turn.user_message ? [turn.user_message] : []),
      turn.reply,
    ]);
    setTrip(toTrip(turn));
  }

  async function submit(message: string) {
    if (!sessionId || pending !== null) return;
    setPending({ text: message });
    setText('');
    setError(null);
    try {
      adopt(await backend.sendMessage(sessionId, { text: message }));
    } catch (reason) {
      // The failed text goes back into the input so it can be sent again.
      setText(message);
      setError(describeError(reason));
    } finally {
      setPending(null);
    }
  }

  /**
   * Sends only the changed trip fields through the message endpoint. The agent
   * then answers and updates the trip state used by the preference chips.
   */
  async function submitDetails(fields: TripFieldsInput) {
    if (!sessionId || detailsBusy) return;
    if (Object.keys(fields).length === 0) {
      setDetailsOpen(false);
      return;
    }

    setDetailsBusy(true);
    setDetailsError(null);
    try {
      adopt(await backend.sendMessage(sessionId, { fields }));
      setDetailsOpen(false);
    } catch (reason) {
      setDetailsError(describeError(reason));
    } finally {
      setDetailsBusy(false);
    }
  }

  function send(event: FormEvent) {
    event.preventDefault();
    const message = text.trim();
    if (message) void submit(message);
  }

  function sendSuggestion(suggestion: string) {
    void submit(suggestion);
  }

  function openDetails() {
    setMenuOpen(false);
    setDetailsError(null);
    setDetailsOpen(true);
  }

  const handleStepHover = useCallback((id: string | null) => {
    setHoveredStepId(id);
  }, []);

  const handleStepClick = useCallback((id: string) => {
    const day = daysRef.current.find((item) =>
      item.steps.some((step) => step.id === id),
    );
    if (day) setSelectedDayNumber(day.dayNumber);
    setSelectedStepId(id);
    setHoveredStepId(null);
  }, []);

  const handleDaySelect = useCallback((dayNumber: number) => {
    setSelectedDayNumber(dayNumber);
    setHoveredStepId(null);
    const day = daysRef.current.find((item) => item.dayNumber === dayNumber);
    setSelectedStepId(day?.steps[0]?.id ?? null);
  }, []);

  const handleToggleSaved = useCallback((stepId: string) => {
    setItinerary((previous) => ({
      ...previous,
      days: previous.days.map((day) => ({
        ...day,
        steps: day.steps.map((step) =>
          step.id === stepId ? { ...step, saved: !step.saved } : step,
        ),
      })),
    }));
  }, []);

  const handleSaveTrip = useCallback(() => {
    setTripSaved((saved) => !saved);
  }, []);

  const handleContinue = useCallback(() => {
    // The booking / trip-summary page is the next iteration. This handler is
    // the single hand-off point: replace the body with the router navigation
    // once that page exists. The button already has hover, pressed and focus
    // states and is not disabled.
  }, []);

  async function share() {
    setMenuOpen(false);
    try {
      if (typeof navigator.share === 'function') {
        await navigator.share({
          title: 'Traveller itinerary',
          text: `Results for "${itinerary.title}"`,
          url: window.location.href,
        });
        return;
      }
      await navigator.clipboard?.writeText(window.location.href);
    } catch {
      // Sharing is a convenience; a cancelled or unavailable API is fine.
    }
  }

  const opening = sessionId === null && error === null;
  const busy = pending !== null || detailsBusy;
  const activeStepId = hoveredStepId ?? selectedStepId;

  const datesLabel = formatTripDates(trip.state);
  const travellers = trip.state.travelers.value;
  const budget = tripBudgetTotal(trip.state) ?? itinerary.costs.budget;

  return (
    <div className="chat-workspace flex h-dvh w-full overflow-hidden bg-canvas font-sans text-ink max-[1000px]:h-auto max-[1000px]:min-h-dvh max-[1000px]:flex-col max-[1000px]:overflow-visible">
      {/* ─── LEFT: AI conversation ─── */}
      <aside
        className="relative flex h-full min-h-0 w-[clamp(260px,18.75vw,360px)] shrink-0 flex-col border-r border-line bg-paper max-[1000px]:h-[78dvh] max-[1000px]:min-h-[540px] max-[1000px]:w-full max-[1000px]:border-r-0 max-[1000px]:border-b"
        aria-labelledby="chat-heading"
      >
        <header
          className="relative flex h-14 shrink-0 items-center gap-2 border-b border-[#e9efec] px-5"
          data-chat-menu
        >
          <h1
            id="chat-heading"
            className="font-display text-[26px] leading-none font-semibold tracking-[-0.045em] text-ink"
          >
            Traveller
          </h1>

          <button
            type="button"
            className="ml-auto inline-flex h-8 items-center gap-1 rounded-md px-1.5 text-[10.5px] font-semibold whitespace-nowrap text-[#253b37] transition-colors hover:bg-tint disabled:opacity-50"
            onClick={() => restart(true)}
            disabled={busy || opening}
            aria-label="New search"
          >
            <Plus size={13} /> New search
          </button>

          <button
            type="button"
            className="grid h-8 w-8 shrink-0 place-items-center rounded-md border border-line bg-white text-[#4d625c] transition-colors hover:border-[#b7d5cb] hover:bg-tint"
            aria-label="Open menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((open) => !open)}
          >
            <PanelLeft size={14} />
          </button>

          {menuOpen && (
            <div
              className="absolute top-[50px] right-4 z-40 grid min-w-[190px] gap-0.5 rounded-lg border border-line bg-white p-1.5 shadow-[0_12px_32px_rgb(0_21_26/0.16)]"
              role="menu"
              aria-label="Main menu"
            >
              <button
                type="button"
                role="menuitem"
                className="flex items-center gap-2 rounded-md px-2.5 py-2 text-left text-[11.5px] font-semibold text-[#253b37] transition-colors hover:bg-tint"
                onClick={() => void share()}
              >
                <Share2 size={13} /> Share itinerary
              </button>
              <button
                type="button"
                role="menuitem"
                className="rounded-md px-2.5 py-2 text-left text-[11.5px] font-semibold text-[#253b37] transition-colors hover:bg-tint"
                onClick={openDetails}
              >
                Trip preferences
              </button>
              <Link
                to="/"
                role="menuitem"
                className="rounded-md px-2.5 py-2 text-[11.5px] font-semibold text-[#253b37] transition-colors hover:bg-tint"
                onClick={() => setMenuOpen(false)}
              >
                Traveller home
              </Link>
              <Link
                to="/status"
                role="menuitem"
                className="rounded-md px-2.5 py-2 text-[11.5px] font-semibold text-[#253b37] transition-colors hover:bg-tint"
                onClick={() => setMenuOpen(false)}
              >
                System status
              </Link>
            </div>
          )}
        </header>

        <div
          className="min-h-0 flex-1 overflow-y-auto px-5 py-5 [scrollbar-width:thin]"
          ref={list}
          tabIndex={0}
        >
          <div
            className="flex flex-col gap-3.5"
            role="log"
            aria-live="polite"
            aria-label="Messages"
          >
            {opening && (
              <p className="text-[11.5px] text-muted">Opening conversation…</p>
            )}

            {messages.length === 0 && !opening && (
              <div className="rounded-lg border border-line bg-white px-4 py-3 text-[12.5px] leading-relaxed text-[#203b35] shadow-[0_1px_2px_rgb(0_21_26/0.03)]">
                <p className="[overflow-wrap:anywhere] whitespace-pre-wrap">
                  {welcomeMessage}
                </p>
              </div>
            )}

            {messages.map((message) => (
              <div
                key={message.id}
                className={`flex min-w-0 flex-col gap-2 ${
                  message.role === 'user' ? 'items-end' : ''
                }`}
              >
                {message.role === 'assistant' ? (
                  <div className="w-full rounded-lg border border-line bg-white px-4 py-3 text-[12.5px] leading-relaxed text-[#203b35] shadow-[0_1px_2px_rgb(0_21_26/0.03)]">
                    <p className="[overflow-wrap:anywhere] whitespace-pre-wrap">
                      {message.content}
                    </p>
                    {message.result && <Results result={message.result} />}
                  </div>
                ) : (
                  <p className="max-w-[92%] self-end rounded-xl rounded-br-[4px] bg-ink px-4 py-3 text-[12px] leading-relaxed text-white [overflow-wrap:anywhere] whitespace-pre-wrap">
                    {message.content}
                  </p>
                )}
              </div>
            ))}

            {pending !== null && (
              <div className="flex flex-col gap-2">
                <p className="max-w-[92%] self-end rounded-xl rounded-br-[4px] bg-ink px-4 py-3 text-[12px] leading-relaxed text-white">
                  {pending.text}
                </p>
                <div className="w-fit rounded-lg border border-line bg-white px-4 py-2.5 text-[11.5px] text-[#7b8e88] shadow-[0_1px_2px_rgb(0_21_26/0.03)]">
                  thinking…
                </div>
              </div>
            )}
          </div>
        </div>

        <div className="shrink-0 border-t border-[#e9efec] px-4 pt-3 pb-1">
          <p className="font-mono text-[8.5px] font-bold tracking-[0.16em] text-[#93a39e] uppercase">
            Refine
          </p>
          <div className="mt-2 flex gap-1.5 overflow-x-auto pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            {suggestions.map((suggestion) => (
              <button
                key={suggestion.label}
                type="button"
                className="inline-flex h-[30px] shrink-0 items-center whitespace-nowrap rounded-full border border-line bg-white px-3 text-[10.5px] font-medium text-[#364d47] transition-colors hover:border-[#b7d5cb] hover:bg-tint disabled:opacity-50"
                onClick={() => sendSuggestion(suggestion.label)}
                disabled={busy || sessionId === null}
                title={suggestion.title}
              >
                {suggestion.label}
              </button>
            ))}
          </div>
        </div>

        {error && (
          <p
            className="mx-3.5 mb-2 shrink-0 rounded-lg border border-[#e7c4ba] bg-[#fdf4f1] px-3 py-2.5 text-[11px] leading-snug text-[#7a2e1c]"
            role="alert"
          >
            {error}
          </p>
        )}
        {sessionId === null && error && (
          <div className="mx-3.5 mb-2 flex shrink-0">
            <button
              type="button"
              className="inline-flex h-8 items-center gap-1.5 rounded-full border border-line bg-white px-3 text-[11px] font-semibold text-[#253b37] transition-colors hover:border-[#b7d5cb] hover:bg-tint"
              onClick={() => restart(false)}
            >
              <RefreshCw size={13} /> Try again
            </button>
          </div>
        )}

        <form
          className="m-3.5 mt-2 grid shrink-0 gap-2 rounded-xl border border-[#dfe8e4] bg-white p-3 shadow-[0_2px_10px_rgb(0_21_26/0.05)] transition focus-within:border-[#8cc7bd] focus-within:ring-2 focus-within:ring-teal/10"
          onSubmit={send}
        >
          <label htmlFor={inputId} className="sr-only">
            Message
          </label>
          <input
            id={inputId}
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="Ask anything or refine your trip..."
            autoComplete="off"
            disabled={busy || sessionId === null}
            className="h-7 w-full min-w-0 border-0 bg-transparent px-0.5 text-[12px] text-ink outline-none placeholder:text-[#8fa09a] disabled:opacity-60"
          />
          <div className="flex items-center justify-between">
            <button
              type="button"
              className="grid h-8 w-8 place-items-center rounded-full text-[#5b716a] transition-colors hover:bg-tint hover:text-ink"
              aria-label="Add an attachment"
              title="Add an attachment"
            >
              <Plus size={16} />
            </button>
            <button
              type="submit"
              className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-ink text-white transition duration-150 hover:bg-[#0b2b33] active:scale-95 active:bg-[#071e24] disabled:bg-[#c8d8d1]"
              disabled={busy || sessionId === null || text.trim() === ''}
              aria-label={pending !== null ? 'Sending…' : 'Send'}
            >
              {pending !== null ? (
                <Check size={15} />
              ) : (
                <ArrowUp size={15} />
              )}
            </button>
          </div>
        </form>
      </aside>

      {/* ─── CENTRE + RIGHT ─── */}
      <div className="grid min-h-0 min-w-0 flex-1 grid-cols-[minmax(0,1.35fr)_minmax(340px,1fr)] max-[1000px]:flex max-[1000px]:flex-col">
        <ItineraryPanel
          itinerary={itinerary}
          selectedDayNumber={selectedDayNumber}
          departure={trip.state.departure.value?.earliest ?? null}
          origin={trip.state.origin.value}
          destination={trip.state.destination.value}
          datesLabel={datesLabel}
          travellers={travellers}
          budget={budget}
          activeStepId={activeStepId}
          selectedStepId={selectedStepId}
          onDaySelect={handleDaySelect}
          onStepHover={handleStepHover}
          onStepClick={handleStepClick}
          onToggleSaved={handleToggleSaved}
          onOpenDetails={openDetails}
        />

        <MapPanel
          itinerary={itinerary}
          selectedDayNumber={selectedDayNumber}
          selectedStepId={selectedStepId}
          hoveredStepId={hoveredStepId}
          budget={budget}
          saved={tripSaved}
          onSaveTrip={handleSaveTrip}
          onContinue={handleContinue}
          onStepHover={handleStepHover}
          onStepClick={handleStepClick}
        />
      </div>

      <TripDetailsDialog
        open={detailsOpen}
        state={trip.state}
        busy={detailsBusy}
        error={detailsError}
        onClose={() => setDetailsOpen(false)}
        onSubmit={(fields) => void submitDetails(fields)}
      />
    </div>
  );
}
