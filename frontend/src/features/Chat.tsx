import {
  ArrowUp,
  CalendarDays,
  Check,
  ChevronDown,
  PanelLeft,
  Pin,
  Plus,
  RefreshCw,
  Share2,
} from 'lucide-react';
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from 'react';
import type { FormEvent, ReactNode } from 'react';
import { ApiError, backend } from '../api/client';
import type {
  ChatInput,
  ChatMessage,
  ChatTurn,
  DayItem,
  Journey,
  PlaceInfo,
  TripFieldsInput,
  TripItinerary,
  TripState,
  TripStateResponse,
  WayChoice,
} from '../api/client';
import { Results } from './chat/Results';
import { CostPanel } from './chat/CostPanel';
import { MessageBody } from './chat/MessageBody';
import { PlaceCards } from './chat/PlaceCards';
import { WayChoices, questionSignature } from './chat/WayChoices';
import { aroundChoices, aroundResults, parseMessage } from './chat/messageBlocks';
import { ColumnDivider, useColumns } from './chat/useColumns';
import { RouteMap } from './chat/RouteMap';
import { RoutePanel } from './chat/RoutePanel';
import { dayOfChange, routeFromItinerary, routeFromJourney, stepIdsOf } from './chat/route';
import type { HintAction } from './chat/route';
import { emptyTripState, requiredFields } from './chat/tripDraft';

/**
 * Planning workspace: three-panel layout.
 *   Left   – chat with the planning agent
 *   Center – the trip as a plan: days side by side, numbered sections
 *   Right  – the map of the chosen day, and the costs
 *
 * The session, message history and trip state come from the same `/api/v1`
 * endpoints the status page uses. The chat itself is text-only here; the
 * compact dates/travellers form sends structured `fields` through the message
 * endpoint once the user changes something.
 */

const chatSessionKey = 'traveller.chatSessionId';

/** What a list of places is called above the map. */
const LIST_LABELS = {
  sights: 'Sights',
  restaurants: 'Restaurants',
  accommodation: 'Places to stay',
} as const;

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

/**
 * The questions about ways the user answered or closed, per conversation:
 * `{access: "<signature>"}`. A question whose answers changed since is open again.
 */
const seenQuestionsKey = (sessionId: string) => `traveller.questions.${sessionId}`;

function readSeenQuestions(sessionId: string): Record<string, string> {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(seenQuestionsKey(sessionId)) ?? '{}');
    return typeof stored === 'object' && stored !== null && !Array.isArray(stored)
      ? (stored as Record<string, string>)
      : {};
  } catch {
    return {};
  }
}

function storeSeenQuestions(sessionId: string, seen: Record<string, string>) {
  try {
    localStorage.setItem(seenQuestionsKey(sessionId), JSON.stringify(seen));
  } catch {
    // Without storage the questions are open again after a reload.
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

/**
 * The stored trip from door to door. Null if the backend has no such
 * endpoint or it failed: the page then only previews search results.
 */
async function loadItinerary(sessionId: string, signal?: AbortSignal) {
  try {
    return await backend.getItinerary(sessionId, signal);
  } catch (reason) {
    if (signal?.aborted) throw reason;
    return null;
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
/** The running chat request; a click on a connection has no text. */
type Pending = { text: string | null };

type DetailsForm = {
  departure: string;
  return: string;
  travelers: string;
  oneWay: boolean;
};

const emptyDetails: DetailsForm = {
  departure: '',
  return: '',
  travelers: '',
  oneWay: false,
};

function detailsFromState(state: TripState): DetailsForm {
  return {
    departure: state.departure.value?.earliest ?? '',
    return: state.return.value?.earliest ?? '',
    travelers: state.travelers.value?.toString() ?? '',
    oneWay: state.trip_type.value === 'one_way',
  };
}

export function ChatPage() {
  const inputId = useId();
  const { container, columns, dragging, handle } = useColumns();
  const list = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const previousMessageCount = useRef(0);
  const [start, setStart] = useState<Start>({ fresh: false });
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [trip, setTrip] = useState<Trip>(emptyTrip);
  const [text, setText] = useState('');
  const [pending, setPending] = useState<Pending | null>(null);
  const [error, setError] = useState<string | null>(null);

  /** The connection picked from the latest search result, and its active step. */
  const [picked, setPicked] = useState<{
    messageId: string;
    journey: Journey;
  } | null>(null);
  /** The trip as the backend stored it: chosen flight, addresses, ways. */
  const [stored, setStored] = useState<TripItinerary | null>(null);
  const [hoveredRouteStepId, setHoveredRouteStepId] = useState<string | null>(
    null,
  );
  const [selectedRouteStepId, setSelectedRouteStepId] = useState<
    string | null
  >(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [datesOpen, setDatesOpen] = useState(false);
  /** The day shown in the plan; null means the first day of the trip. */
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const [details, setDetails] = useState<DetailsForm>(emptyDetails);
  const [detailsBusy, setDetailsBusy] = useState(false);
  const [detailsError, setDetailsError] = useState<string | null>(null);
  /** The questions about ways that are answered or closed: way → signature. */
  const [seenQuestions, setSeenQuestions] = useState<Record<string, string>>({});
  /** The pinned questions as one line, while the user writes about something else. */
  const [questionsCollapsed, setQuestionsCollapsed] = useState(false);

  // Open the conversation: reuse the remembered session or create a new one.
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    function show(
      id: string,
      history: ChatMessage[],
      loaded: Trip,
      plan: TripItinerary | null,
    ) {
      setMessages(history);
      setTrip(loaded);
      setStored(plan);
      setSeenQuestions(readSeenQuestions(id));
      setQuestionsCollapsed(false);
      setSessionId(id);
    }

    async function open() {
      const remembered = start.fresh ? '' : readSessionId();
      if (remembered) {
        try {
          const [history, loaded, plan] = await Promise.all([
            loadHistory(remembered, signal),
            loadTrip(remembered, signal),
            loadItinerary(remembered, signal),
          ]);
          show(remembered, history, loaded, plan);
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
      show(
        created.id,
        [],
        await loadTrip(created.id, signal),
        await loadItinerary(created.id, signal),
      );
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

  // The compact details form mirrors the server-side trip state.
  useEffect(() => {
    setDetails(detailsFromState(trip.state));
  }, [trip.state]);

  function restart(fresh: boolean) {
    setSessionId(null);
    setError(null);
    setDetailsError(null);
    setDatesOpen(false);
    if (fresh) {
      setMessages([]);
      setTrip(emptyTrip);
      setStored(null);
      setPicked(null);
      setSelectedRouteStepId(null);
      setSelectedDate(null);
      setDetails(emptyDetails);
    }
    setStart({ fresh });
  }

  /** Shows the reply and syncs the trip state used by the details form. */
  function adopt(turn: ChatTurn) {
    setMessages((current) => [
      ...current,
      ...(turn.user_message ? [turn.user_message] : []),
      turn.reply,
    ]);
    setTrip(toTrip(turn));
    // A list of places is for one day: show that day in the plan and on the map.
    // A list of places to stay belongs to no day.
    if (turn.reply.suggestions?.date) {
      setSelectedDate(turn.reply.suggestions.date);
      setSelectedRouteStepId(null);
    }
  }

  /** Loads the plan again after an answer and shows the day the answer changed. */
  async function refreshPlan(id: string) {
    const next = await loadItinerary(id);
    const day = dayOfChange(stored, next);
    setStored(next);
    if (day) {
      setSelectedDate(day);
      setSelectedRouteStepId(null);
    }
  }

  /** Marks questions as answered or closed, as they are asked right now. */
  function markSeen(kinds: string[], plan: TripItinerary | null = stored) {
    if (!sessionId) return;
    const next = { ...seenQuestions };
    for (const choice of plan?.way_choices ?? [])
      if (kinds.includes(choice.kind)) next[choice.kind] = questionSignature(choice);
    setSeenQuestions(next);
    storeSeenQuestions(sessionId, next);
  }

  /** Pins questions again that were answered or closed. */
  function reopenQuestions(kinds: string[]) {
    if (!sessionId) return;
    const next = Object.fromEntries(
      Object.entries(seenQuestions).filter(([kind]) => !kinds.includes(kind)),
    );
    setSeenQuestions(next);
    storeSeenQuestions(sessionId, next);
    setQuestionsCollapsed(false);
  }

  async function submit(message: string) {
    if (!sessionId || pending !== null) return;
    setPending({ text: message });
    setText('');
    setError(null);
    // The user writes about something else: the open questions stay pinned, as one line.
    setQuestionsCollapsed(true);
    try {
      adopt(await backend.sendMessage(sessionId, { text: message, ...focus() }));
      // The answer may have chosen a flight, planned a way or filled a day.
      await refreshPlan(sessionId);
    } catch (reason) {
      // The failed text goes back into the input so it can be sent again.
      setText(message);
      setError(describeError(reason));
    } finally {
      setPending(null);
    }
  }

  /**
   * Chooses a connection of the latest search result. The backend stores it,
   * the agent answers with the next question ("where do you start?").
   */
  async function choose(journey: Journey) {
    if (!sessionId || pending !== null || detailsBusy) return;
    setPending({ text: null });
    setError(null);
    try {
      adopt(
        await backend.sendMessage(sessionId, {
          fields: { selected_journey: journey.id },
        }),
      );
      setStored(await loadItinerary(sessionId));
      setSelectedRouteStepId(null);
    } catch (reason) {
      setError(describeError(reason));
    } finally {
      setPending(null);
    }
  }

  /**
   * The day open in the plan, sent with every message once a connection is
   * chosen: "welche Restaurants gibt es?" is then about that day.
   */
  function focus(): { fields?: { selected_day: string } } {
    return stored?.status === 'planned' && shownDay
      ? { fields: { selected_day: shownDay.date } }
      : {};
  }

  /** Puts a place of the latest list into its day, as a click instead of "Nummer 2". */
  async function addPlace(place: PlaceInfo) {
    if (!sessionId || pending !== null || detailsBusy) return;
    setPending({ text: null });
    setError(null);
    try {
      adopt(
        await backend.sendMessage(sessionId, {
          fields: { picked_place: place.id, ...focus().fields },
        }),
      );
      await refreshPlan(sessionId);
    } catch (reason) {
      setError(describeError(reason));
    } finally {
      setPending(null);
    }
  }

  /**
   * Changes a way by the answer clicked in the pinned question. The agent
   * answers with the way as it is planned now; the question is answered.
   */
  async function chooseWay(kind: string, key: string) {
    if (!sessionId || pending !== null || detailsBusy) return;
    setPending({ text: null });
    setError(null);
    try {
      adopt(await backend.sendMessage(sessionId, { fields: { way_choices: { [kind]: key } } }));
      const next = await loadItinerary(sessionId);
      setStored(next);
      markSeen([kind], next);
      setSelectedRouteStepId(null);
    } catch (reason) {
      setError(describeError(reason));
    } finally {
      setPending(null);
    }
  }

  /**
   * A click in the plan that changes it: where a day starts or ends, a time
   * for an open idea, an idea to remove. The backend writes the click into the
   * chat as a sentence of the user, and the agent answers it.
   */
  async function planClick(fields: NonNullable<ChatInput['fields']>) {
    if (!sessionId || pending !== null || detailsBusy) return;
    setPending({ text: null });
    setError(null);
    try {
      adopt(await backend.sendMessage(sessionId, { fields: { ...fields, ...focus().fields } }));
      await refreshPlan(sessionId);
    } catch (reason) {
      setError(describeError(reason));
    } finally {
      setPending(null);
    }
  }

  /** What a hint in the plan offers. */
  function runHint(action: HintAction) {
    if (action.kind === 'write') {
      // Only the user knows the answer: the message input is where it goes.
      input.current?.focus();
      input.current?.scrollIntoView?.({ block: 'nearest' });
    } else if (action.kind === 'say') void submit(action.text);
    else void planClick({ day_ends: { date: action.date, [action.end]: 'stay' } });
  }

  const setIdeaTime = (item: DayItem, start: string) =>
    void planClick({ entry: { date: item.date, title: item.title, start } });
  const removeIdea = (item: DayItem) =>
    void planClick({ entry: { date: item.date, title: item.title, remove: true } });

  /**
   * Sends only the changed dates/travellers as structured fields through the
   * same message endpoint. The agent then answers and updates the trip state.
   */
  async function submitDetails(event: FormEvent) {
    event.preventDefault();
    if (!sessionId || detailsBusy) return;

    const current = detailsFromState(trip.state);
    const fields: TripFieldsInput = {};
    if (details.departure !== current.departure)
      fields.departure = details.departure || null;

    if (details.oneWay !== current.oneWay)
      fields.trip_type = details.oneWay ? 'one_way' : 'round_trip';

    if (details.oneWay) {
      if (current.return) fields.return = null;
    } else if (details.return !== current.return) {
      fields.return = details.return || null;
    }

    if (details.travelers !== current.travelers)
      fields.travelers = details.travelers.trim()
        ? Number(details.travelers)
        : null;

    if (Object.keys(fields).length === 0) {
      setDatesOpen(false);
      return;
    }

    setDetailsBusy(true);
    setDetailsError(null);
    try {
      adopt(await backend.sendMessage(sessionId, { fields }));
      setStored(await loadItinerary(sessionId));
      setDatesOpen(false);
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

  async function share() {
    try {
      if (typeof navigator.share === 'function') {
        await navigator.share({
          title: 'Traveller itinerary',
          text: route ? `Trip: ${route.title}` : 'Traveller trip',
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

  // The newest search result decides what the plan and the map show: the
  // connection the user picked from it, otherwise its first one.
  const latest = useMemo(() => {
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      const result = messages[index].result;
      if (!result) continue;
      const journeys =
        result.journeys.length > 0
          ? result.journeys
          : (result.alternative?.journeys ?? []);
      return journeys.length > 0
        ? { messageId: messages[index].id, journeys }
        : null;
    }
    return null;
  }, [messages]);
  const shownJourney = latest
    ? picked?.messageId === latest.messageId
      ? picked.journey
      : latest.journeys[0]
    : null;
  // What the backend stored wins; until a connection is chosen the first
  // search result is shown as a preview.
  const origin = trip.state.origin.value;
  const destination = trip.state.destination.value;
  const travelers = trip.state.travelers.value ?? 1;
  const route = useMemo(() => {
    const title = origin && destination ? `${origin} → ${destination}` : null;
    const planned = stored ? routeFromItinerary(stored, title, travelers) : null;
    return (
      planned ?? (shownJourney ? routeFromJourney(shownJourney, travelers) : null)
    );
  }, [stored, shownJourney, origin, destination, travelers]);
  // The day shown in the plan and on the map: the chosen one, else the first.
  const plannedDays = route?.days.filter((day) => !day.locked) ?? [];
  const shownDay =
    plannedDays.find((day) => day.date === selectedDate) ?? plannedDays[0] ?? null;
  // A section or a single leg the user points at; the map zooms to its steps.
  const activeRouteId = hoveredRouteStepId ?? selectedRouteStepId;
  const activeStepIds = route ? stepIdsOf(route, activeRouteId) : [];
  const activeSection = [...(shownDay?.sections ?? []), ...(shownDay?.ideas ?? [])].find(
    (section) =>
      section.id === activeRouteId ||
      section.steps.some((step) => step.id === activeRouteId),
  );
  const dayLabel = shownDay
    ? `Day ${plannedDays.indexOf(shownDay) + 1} · ${activeSection?.title ?? shownDay.label}`
    : null;
  // The newest list of sights or restaurants: only its places can be added.
  const offered = useMemo(() => {
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      const suggestions = messages[index].suggestions;
      if (suggestions) return { messageId: messages[index].id, suggestions };
    }
    return null;
  }, [messages]);
  // The ways with several answers, as they are planned now: questions that stay
  // pinned above the input until they are answered or closed.
  const wayQuestions = useMemo(() => stored?.way_choices ?? [], [stored]);
  const openQuestions = useMemo(
    () =>
      wayQuestions.filter((choice) => seenQuestions[choice.kind] !== questionSignature(choice)),
    [wayQuestions, seenQuestions],
  );
  // A question that is new, or open again, is shown in full.
  const openKinds = openQuestions.map((choice) => choice.kind).join(',');
  const previousOpenKinds = useRef('');
  useEffect(() => {
    const before = new Set(previousOpenKinds.current.split(','));
    previousOpenKinds.current = openKinds;
    if (openKinds.split(',').some((kind) => kind && !before.has(kind)))
      setQuestionsCollapsed(false);
  }, [openKinds]);
  // On the map while it is the answer the user is looking at, on its own day.
  const lastMessage = messages[messages.length - 1];
  const candidates =
    offered &&
    lastMessage?.id === offered.messageId &&
    // Places to stay belong to no day: they are shown on whatever day is open.
    (offered.suggestions.date === null || shownDay?.date === offered.suggestions.date)
      ? offered.suggestions.places.flatMap((place, index) =>
          place.coordinates
            ? [{
                id: place.id,
                number: index + 1,
                name: place.name,
                lat: place.coordinates.latitude,
                lng: place.coordinates.longitude,
              }]
            : [],
        )
      : [];
  const handleRouteStepClick = useCallback((id: string) => {
    // A second click on the same entry shows the whole day again.
    setSelectedRouteStepId((current) => (current === id ? null : id));
    setHoveredRouteStepId(null);
  }, []);
  const handleSelectDay = useCallback((date: string) => {
    setSelectedDate(date);
    setSelectedRouteStepId(null);
    setHoveredRouteStepId(null);
  }, []);
  // "01.–04.12.2026 · 3 nights · 1 traveller" next to the title.
  const meta = useMemo(() => {
    if (!route || route.days.length === 0) return null;
    const first = route.days[0].date;
    const last = route.days[route.days.length - 1].date;
    const short = (date: string) => `${date.slice(8, 10)}.${date.slice(5, 7)}.`;
    const nights = route.days.length - 1;
    return [
      first === last
        ? `${short(first)}${first.slice(0, 4)}`
        : `${short(first)}–${short(last)}${last.slice(0, 4)}`,
      ...(nights > 0 ? [`${nights} ${nights === 1 ? 'night' : 'nights'}`] : []),
      `${travelers} ${travelers === 1 ? 'traveller' : 'travellers'}`,
    ].join(' · ');
  }, [route, travelers]);

  return (
    <div className="h-dvh w-full overflow-hidden bg-canvas font-sans text-ink max-[1000px]:h-auto max-[1000px]:min-h-dvh max-[1000px]:overflow-visible">
      {/* On wide screens the user sets the widths with the two dividers. */}
      <div
        ref={container}
        className="relative grid h-full min-h-0 max-[1000px]:flex max-[1000px]:h-auto max-[1000px]:min-h-dvh max-[1000px]:flex-col"
        style={{
          gridTemplateColumns: `${columns.chat * 100}% ${columns.plan * 100}% minmax(0, 1fr)`,
        }}
      >
        <ColumnDivider
          label="Resize chat"
          position={columns.chat}
          active={dragging === 'chat'}
          {...handle('chat')}
        />
        <ColumnDivider
          label="Resize plan"
          position={columns.chat + columns.plan}
          active={dragging === 'plan'}
          {...handle('plan')}
        />
        {/* ─── LEFT: chat panel ─── */}
        <section
          className="relative flex h-full min-h-0 min-w-0 flex-col border-r border-line bg-paper max-[1000px]:h-[84dvh] max-[1000px]:min-h-[540px] max-[1000px]:border-b max-[1000px]:border-r-0"
          aria-labelledby="chat-heading"
        >
          <div
            className="relative flex h-14 min-h-14 shrink-0 items-center gap-2 border-b border-[#e9efec] px-5"
            data-chat-menu
          >
            <h2
              id="chat-heading"
              className="min-w-0 truncate font-display text-[26px] font-semibold leading-none tracking-[-0.045em] text-ink"
            >
              Traveller
            </h2>

            <div className="ml-auto flex items-center gap-0.5">
              <button
                type="button"
                className="inline-flex h-8 items-center gap-1 rounded-md px-1.5 text-[10.5px] font-semibold whitespace-nowrap text-[#253b37] transition-colors hover:bg-tint disabled:opacity-50"
                onClick={() => restart(true)}
                disabled={busy || opening}
                aria-label="New search"
              >
                <Plus size={13} />
                <span className="max-[1400px]:hidden">New search</span>
              </button>
              <button
                type="button"
                className="grid h-8 w-8 shrink-0 place-items-center rounded-md text-[#4d625c] transition-colors hover:bg-tint"
                onClick={() => void share()}
                aria-label="Share this itinerary"
                title="Share this itinerary"
              >
                <Share2 size={14} />
              </button>
              <button
                type="button"
                className="grid h-8 w-8 shrink-0 place-items-center rounded-md border border-line bg-white text-[#4d625c] transition-colors hover:border-[#b7d5cb] hover:bg-tint"
                aria-label="Open menu"
                aria-expanded={menuOpen}
                onClick={() => {
                  setMenuOpen((open) => !open);
                  setDatesOpen(false);
                }}
              >
                <PanelLeft size={14} />
              </button>
            </div>

            {menuOpen && (
              <div
                className="absolute top-[50px] right-4 z-40 grid min-w-[190px] gap-0.5 rounded-lg border border-line bg-white p-1.5 shadow-[0_12px_32px_rgb(0_21_26/0.16)]"
                role="menu"
                aria-label="Main menu"
              >
                <button
                  type="button"
                  role="menuitem"
                  className="rounded-md px-2.5 py-2 text-left text-[11.5px] font-semibold text-[#253b37] transition-colors hover:bg-tint"
                  onClick={() => {
                    setMenuOpen(false);
                    void share();
                  }}
                >
                  Share itinerary
                </button>
                <a
                  href="/"
                  role="menuitem"
                  className="rounded-md px-2.5 py-2 text-[11.5px] font-semibold text-[#253b37] transition-colors hover:bg-tint"
                  onClick={() => setMenuOpen(false)}
                >
                  Traveller home
                </a>
                <a
                  href="/status"
                  role="menuitem"
                  className="rounded-md px-2.5 py-2 text-[11.5px] font-semibold text-[#253b37] transition-colors hover:bg-tint"
                  onClick={() => setMenuOpen(false)}
                >
                  System status
                </a>
              </div>
            )}
          </div>

          <button
            type="button"
            className="flex min-h-[46px] w-full shrink-0 items-center gap-2 border-b border-line bg-paper px-4 py-2.5 text-left text-[11.5px] font-semibold text-[#253b37] transition-colors hover:bg-tint"
            aria-expanded={datesOpen}
            onClick={() => {
              setDatesOpen((open) => !open);
              setMenuOpen(false);
              setDetailsError(null);
            }}
          >
            <CalendarDays size={15} />
            <span>Dates &amp; travelers</span>
            <ChevronDown
              size={15}
              className={`ml-0.5 transition-transform ${datesOpen ? 'rotate-180' : ''}`}
            />
          </button>

          {datesOpen && (
            <form
              className="grid shrink-0 gap-2 border-b border-line bg-paper px-4 pt-2.5 pb-3 text-[11px]"
              onSubmit={submitDetails}
            >
              <div className="grid gap-1">
                <label
                  htmlFor="chat-departure"
                  className="font-semibold text-[#64736d]"
                >
                  Departure
                </label>
                <input
                  id="chat-departure"
                  type="date"
                  value={details.departure}
                  onChange={(event) =>
                    setDetails((current) => ({
                      ...current,
                      departure: event.target.value,
                    }))
                  }
                  disabled={detailsBusy}
                  className="min-h-8 min-w-0 rounded-md border border-line bg-white px-2 py-1 text-[0.76rem] text-forest-deep outline-none focus:border-forest"
                />
              </div>
              <div className="grid gap-1">
                <label
                  htmlFor="chat-return"
                  className="font-semibold text-[#64736d]"
                >
                  Return
                </label>
                <input
                  id="chat-return"
                  type="date"
                  value={details.return}
                  onChange={(event) =>
                    setDetails((current) => ({
                      ...current,
                      return: event.target.value,
                    }))
                  }
                  disabled={detailsBusy || details.oneWay}
                  className="min-h-8 min-w-0 rounded-md border border-line bg-white px-2 py-1 text-[0.76rem] text-forest-deep outline-none focus:border-forest disabled:bg-mist disabled:opacity-60"
                />
              </div>
              <div className="flex items-end gap-2">
                <div className="grid flex-1 gap-1">
                  <label
                    htmlFor="chat-travelers"
                    className="font-semibold text-[#64736d]"
                  >
                    Travelers
                  </label>
                  <input
                    id="chat-travelers"
                    type="number"
                    min={1}
                    inputMode="numeric"
                    value={details.travelers}
                    onChange={(event) =>
                      setDetails((current) => ({
                        ...current,
                        travelers: event.target.value,
                      }))
                    }
                    disabled={detailsBusy}
                    className="min-h-8 min-w-0 rounded-md border border-line bg-white px-2 py-1 text-[0.76rem] text-forest-deep outline-none focus:border-forest"
                  />
                </div>
                <label className="flex min-h-8 items-center gap-1.5 pb-1 font-medium text-[#1d3a34]">
                  <input
                    type="checkbox"
                    checked={details.oneWay}
                    onChange={(event) =>
                      setDetails((current) => ({
                        ...current,
                        oneWay: event.target.checked,
                      }))
                    }
                    disabled={detailsBusy}
                    className="size-3.5 accent-forest"
                  />
                  One-way
                </label>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="submit"
                  disabled={detailsBusy || sessionId === null}
                  className="inline-flex h-9 items-center gap-1.5 rounded-full bg-ink px-4 text-[11.5px] font-semibold text-white transition hover:bg-[#0b2b33] active:translate-y-px active:bg-[#071e24] disabled:opacity-60"
                >
                  {detailsBusy ? (
                    <>
                      <RefreshCw size={13} className="animate-spin" /> Updating…
                    </>
                  ) : (
                    <>
                      <Check size={13} /> Update trip
                    </>
                  )}
                </button>
                {detailsError && (
                  <p
                    className="min-w-0 text-[0.7rem] leading-snug text-[#7a2e1c]"
                    role="alert"
                  >
                    {detailsError}
                  </p>
                )}
              </div>
            </form>
          )}

          <div
            className="min-h-0 flex-1 overflow-y-auto bg-paper [scrollbar-width:thin]"
            ref={list}
            tabIndex={0}
          >
            <div
              className="flex flex-col gap-3.5 px-4 pt-[18px] pb-3.5"
              role="log"
              aria-live="polite"
              aria-label="Messages"
            >
              {opening && (
                <p className="text-[0.78rem] text-muted">
                  Opening conversation…
                </p>
              )}

              {messages.length === 0 && !opening && (
                <p className="m-0 flex max-w-full min-w-0 flex-col gap-2 rounded-lg border border-line bg-white px-4 py-3 text-[12.5px] leading-relaxed text-[#203b35] shadow-[0_1px_2px_rgb(0_21_26/0.03)]">
                  Hi! Tell me where you want to travel from, where to and when.
                  I will ask for everything else.
                </p>
              )}

              {messages.map((message) => (
                <div
                  key={message.id}
                  className={`flex min-w-0 flex-col gap-1.5 ${
                    message.role === 'user' ? 'items-end' : ''
                  }`}
                >
                  {message.role === 'assistant' ? (
                    <AssistantMessage
                      content={message.content}
                      choices={message.choices?.length ? message.choices : null}
                      pinned={
                        // The ways of this answer that still have a question, and whether it is open.
                        (message.choices ?? [])
                          .map((choice) => choice.kind)
                          .filter((kind) => wayQuestions.some((choice) => choice.kind === kind))
                      }
                      pinnedOpen={(message.choices ?? []).some((choice) =>
                        openQuestions.some((open) => open.kind === choice.kind),
                      )}
                      onShowQuestions={reopenQuestions}
                      places={
                        message.suggestions && (
                          <PlaceCards
                            suggestions={message.suggestions}
                            addedIds={
                              new Set(
                                message.suggestions.kind === 'accommodation'
                                  ? [stored?.places.accommodation?.info?.id ?? '']
                                  : (stored?.items ?? [])
                                      .filter(
                                        (item) =>
                                          // A list without a day: in the plan on any day.
                                          !message.suggestions?.date ||
                                          item.date === message.suggestions.date,
                                      )
                                      .flatMap((item) => (item.place.id ? [item.place.id] : [])),
                              )
                            }
                            disabled={busy || message.id !== offered?.messageId}
                            onAdd={(place) => void addPlace(place)}
                          />
                        )
                      }
                      results={
                        message.result && (
                        <Results
                          result={message.result}
                          selection={
                            message.id !== latest?.messageId
                              ? undefined
                              : stored
                                ? {
                                    // The backend stores the choice.
                                    selectedId: route?.chosen
                                      ? route.journeyId
                                      : null,
                                    chosen: true,
                                    disabled: busy,
                                    onSelect: (journey) => void choose(journey),
                                  }
                                : route
                                  ? {
                                      selectedId: shownJourney?.id ?? null,
                                      chosen: false,
                                      onSelect: (journey) => {
                                        setPicked({
                                          messageId: message.id,
                                          journey,
                                        });
                                        setSelectedRouteStepId(null);
                                      },
                                    }
                                  : undefined
                          }
                        />
                        )
                      }
                    />
                  ) : (
                    <p className="m-0 max-w-[92%] self-end rounded-xl rounded-br-[4px] bg-ink px-4 py-3 text-[12px] leading-relaxed text-white [overflow-wrap:anywhere]">
                      {message.content}
                    </p>
                  )}
                </div>
              ))}

              {pending !== null && (
                <div className="flex flex-col gap-1.5">
                  {pending.text !== null && (
                    <p className="m-0 max-w-[92%] self-end rounded-xl rounded-br-[4px] bg-ink px-4 py-3 text-[12px] leading-relaxed text-white [overflow-wrap:anywhere]">
                      {pending.text}
                    </p>
                  )}
                  <p className="m-0 w-fit animate-pulse rounded-lg border border-line bg-white px-4 py-2.5 text-[11.5px] text-[#7b8e88] shadow-[0_1px_2px_rgb(0_21_26/0.03)]">
                    thinking…
                  </p>
                </div>
              )}
            </div>

          </div>

          {error && (
            <p
              className="mx-3 mb-2 shrink-0 rounded-lg border border-[#e1baab] bg-[#fdf4f1] px-3 py-2.5 text-[0.82rem] text-[#7a2e1c]"
              role="alert"
            >
              {error}
            </p>
          )}
          {sessionId === null && error && (
            <div className="mx-4 mb-2 flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2">
              <button
                className="inline-flex min-h-[42px] items-center justify-center gap-2 rounded-md border border-[#c9d1d1] bg-surface px-3.5 py-2.5 text-[0.79rem] font-bold text-ink hover:border-teal hover:bg-tint"
                type="button"
                onClick={() => restart(false)}
              >
                <RefreshCw size={15} /> Try again
              </button>
            </div>
          )}

          <WayChoices
            // A new conversation, and questions that are asked again, start with the first one.
            key={`${sessionId ?? 'none'}-${openQuestions.length > 0}`}
            questions={openQuestions}
            collapsed={questionsCollapsed}
            onToggle={() => setQuestionsCollapsed((value) => !value)}
            disabled={busy}
            onAnswer={(kind, key) => void chooseWay(kind, key)}
            onKeep={(kind) => markSeen([kind])}
            onDismiss={() => markSeen(openQuestions.map((choice) => choice.kind))}
          />

          <form
            className="m-3.5 mt-2 flex shrink-0 items-center gap-1.5 rounded-xl border border-[#dfe8e4] bg-white p-2.5 shadow-[0_2px_10px_rgb(0_21_26/0.05)] transition focus-within:border-[#8cc7bd] focus-within:ring-2 focus-within:ring-teal/10"
            onSubmit={send}
          >
            <label htmlFor={inputId} className="sr-only">
              Message
            </label>
            <button
              type="button"
              className="grid h-8 w-8 shrink-0 place-items-center rounded-full text-[#5b716a] transition-colors hover:bg-tint hover:text-ink"
              aria-label="Add an attachment"
              title="Add an attachment"
            >
              <Plus size={18} />
            </button>
            <input
              id={inputId}
              ref={input}
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder="Ask anything or refine your trip..."
              autoComplete="off"
              disabled={busy || sessionId === null}
              className="h-8 min-w-0 flex-1 border-0 bg-transparent px-0.5 text-[12px] text-ink outline-none placeholder:text-[#8fa09a] disabled:opacity-60"
            />
            <button
              type="submit"
              className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-ink text-white transition duration-150 hover:bg-[#0b2b33] active:scale-95 active:bg-[#071e24] disabled:bg-[#c8d8d1]"
              disabled={busy || sessionId === null || text.trim() === ''}
              aria-label={pending !== null ? 'Sending…' : 'Send'}
            >
              {pending !== null ? (
                <Check size={18} />
              ) : (
                <ArrowUp size={18} />
              )}
            </button>
          </form>
        </section>

        {/* ─── CENTER: the trip as a plan; RIGHT: the map of the chosen day and the costs ─── */}
        <RoutePanel
          route={route}
          meta={meta}
          day={shownDay}
          onSelectDay={handleSelectDay}
          activeId={activeRouteId}
          onHover={setHoveredRouteStepId}
          onSelect={handleRouteStepClick}
          busy={busy || sessionId === null}
          onAction={runHint}
          onSetTime={setIdeaTime}
          onRemove={removeIdea}
          changeable={wayQuestions.map((choice) => choice.kind)}
          onOtherWays={(kind) => reopenQuestions([kind])}
        />
        <RouteMap
          steps={shownDay?.steps ?? []}
          activeIds={activeStepIds}
          label={
            // A fresh list that belongs to no day: the map shows it, not a day.
            candidates.length > 0 && offered && offered.suggestions.date === null && !activeSection
              ? `${LIST_LABELS[offered.suggestions.kind]} near ${offered.suggestions.near.label}${
                  offered.suggestions.radius_km
                    ? ` · within ${String(offered.suggestions.radius_km).replace('.', ',')} km`
                    : ''
                }`
              : dayLabel
          }
          onStepClick={handleRouteStepClick}
          candidates={candidates}
          candidatesOnly={offered?.suggestions.date === null}
          area={
            candidates.length > 0 && offered?.suggestions.radius_km
              ? {
                  lat: offered.suggestions.near.latitude,
                  lng: offered.suggestions.near.longitude,
                  radiusKm: offered.suggestions.radius_km,
                  label: offered.suggestions.near.label,
                }
              : null
          }
          footer={
            <CostPanel
              costs={route?.costs ?? null}
              budget={trip.state.budget.value}
            />
          }
        />
      </div>
    </div>
  );
}

/**
 * An answer of the agent: laid out in blocks instead of one run of text. With
 * a search result, the cards take the place of the numbered list in the text.
 */
function AssistantMessage({
  content,
  results,
  places,
  choices,
  pinned,
  pinnedOpen,
  onShowQuestions,
}: {
  content: string;
  results: ReactNode;
  /** Cards for a list of sights or restaurants. */
  places: ReactNode;
  /** The ways this answer planned that have several answers. */
  choices: WayChoice[] | null;
  /** Of those, the ways that still have a question: they can be pinned again. */
  pinned: string[];
  /** True while one of them is pinned above the input. */
  pinnedOpen: boolean;
  onShowQuestions: (kinds: string[]) => void;
}) {
  const cards = results || places;
  const { before, after } = useMemo(() => {
    // The pinned question shows the ways to choose from: the text leaves their lists out.
    if (choices) return aroundChoices(content, choices.map((choice) => choice.advice));
    const blocks = parseMessage(content);
    return cards ? aroundResults(blocks) : { before: blocks, after: [] };
  }, [content, choices, cards]);
  return (
    <div className="flex max-w-full min-w-0 flex-col gap-2 rounded-lg border border-line bg-white px-4 py-3 text-[12.5px] leading-relaxed text-[#203b35] shadow-[0_1px_2px_rgb(0_21_26/0.03)]">
      <MessageBody blocks={before} />
      {results}
      {places}
      {pinned.length > 0 && (
        <p className="m-0 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border border-line bg-white px-3 py-1.5 text-[0.78rem] leading-snug text-forest-deep">
          <Pin size={13} className="shrink-0 text-forest" aria-hidden="true" />
          <span className="min-w-0 flex-1">
            {pinned.length === 1
              ? 'There are other options for this way.'
              : `There are other options for ${pinned.length} of these ways.`}{' '}
            {pinnedOpen ? 'The question is pinned below.' : 'The plan stays as it is.'}
          </span>
          {!pinnedOpen && (
            <button
              type="button"
              className="shrink-0 rounded-full px-2 py-0.5 text-[0.74rem] font-semibold text-forest hover:bg-forest-soft"
              onClick={() => onShowQuestions(pinned)}
            >
              Ask again
            </button>
          )}
        </p>
      )}
      <MessageBody blocks={after} />
    </div>
  );
}
