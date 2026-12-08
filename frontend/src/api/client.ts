/**
 * Central access to the Traveller backend. Every API path lives in this file;
 * components call the functions in `backend` instead of using fetch directly.
 *
 * Requests use relative URLs. During development the Vite proxy forwards
 * `/api` to Django (see vite.config.ts).
 */

export const API_BASE = '/api/v1';

export type HealthStatus = { status: 'ok'; database: 'ok' };

export type PlanningSession = {
  id: string;
  title: string;
  /** ISO 8601 timestamp in UTC. */
  created_at: string;
};

export type FieldErrors = Record<string, string[]>;

/** Every list endpoint answers with this page shape. */
export type Paginated<T> = {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
};

/** A city with flight data, e.g. Lissabon in Portugal. */
export type Place = {
  /** Canonical name; the trip form sends exactly this. */
  name: string;
  country: string;
  /** Other spellings and codes in lower case, e.g. "lisbon", "lis". */
  aliases: string[];
};

export type ReferenceSplit = 'train' | 'validation' | 'test';
export type ReferenceLevel = 'easy' | 'medium' | 'hard';

export type BenchmarkDataset = {
  slug: string;
  name: string;
  version: string;
  license: string;
  license_url: string;
  source_url: string;
  homepage_url: string;
  citation: string;
  notice: string;
};

/** Historical TravelPlanner case as listed (without the large fields). */
export type ReferenceCaseSummary = {
  id: string;
  data_kind: 'historical_benchmark';
  dataset: BenchmarkDataset;
  split: ReferenceSplit;
  level: ReferenceLevel;
  query: string;
  org: string;
  dest: string;
  days: number;
  visiting_city_number: number | null;
  date: string[];
  people_number: number | null;
  local_constraint: Record<string, unknown> | null;
  budget: { amount: number; currency: string; basis: string } | null;
  has_annotated_plan: boolean;
};

export type ReferenceCaseQuery = {
  split?: ReferenceSplit;
  level?: ReferenceLevel;
  days?: number;
  page?: number;
};

/** How the planner learned a trip value. */
export type Provenance = 'confirmed' | 'inferred' | 'unknown';
export type Field<T> = { value: T | null; provenance: Provenance };
export type Money = {
  amount: number;
  currency: string;
  basis: 'per_person' | 'trip_total';
};

/** Dates as YYYY-MM-DD; a fixed day has `earliest === latest`. */
export type DateWindow = { earliest: string; latest: string };
export type TripType = 'round_trip' | 'one_way';

export type TripState = {
  origin: Field<string>;
  destination: Field<string>;
  departure: Field<DateWindow>;
  /** Window of the return flight. */
  return: Field<DateWindow>;
  /** An unknown trip type counts as a round trip. */
  trip_type: Field<TripType>;
  travelers: Field<number>;
  /** For a round trip: price of both flights together. */
  budget: Field<Money>;
  /** Per direction. */
  max_stops: Field<number>;
};

/**
 * Trip values set directly, without chat text. Every field is optional and
 * `null` clears it.
 */
export type TripFieldsInput = {
  origin?: string | null;
  destination?: string | null;
  /** A plain YYYY-MM-DD is a fixed day. */
  departure?: string | DateWindow | null;
  return?: string | DateWindow | null;
  trip_type?: TripType | null;
  travelers?: number | null;
  /** A plain number is EUR per person. */
  budget?: number | Money | null;
  max_stops?: number | null;
};

export type TripStateResponse = {
  trip_state: TripState;
  /** Required fields the planner still needs, in asking order. */
  missing_fields: string[];
};

export type Coordinates = { latitude: number; longitude: number };
/** The concrete airport or station of a leg, e.g. "BER". */
export type Stop = {
  name: string | null;
  code: string | null;
  coordinates: Coordinates | null;
};
export type Leg = {
  mode: string;
  origin: string;
  destination: string;
  /** ISO local time with offset, e.g. 2027-05-20T06:40:00+02:00. */
  departure: string;
  arrival: string;
  carrier: string | null;
  number: string | null;
  /** Missing in results stored before stops existed. */
  origin_stop?: Stop | null;
  destination_stop?: Stop | null;
};
export type Offer = {
  id: string;
  provider: string;
  price: Money;
  /** True for cached or table prices that are not a bookable quote. */
  is_price_estimate?: boolean;
  booking_url?: string | null;
};
/** One direction of a journey. */
export type FlightPart = {
  id: string;
  legs: Leg[];
  offers: Offer[];
  duration_minutes: number;
  stops: number;
  price: Money | null;
};
/** The outbound flight plus, for a round trip, the return flight. */
export type Journey = FlightPart & {
  /** The return flight; null for one-way. */
  inbound: FlightPart | null;
  /** Outbound + inbound; equals `price` for one-way. */
  total_price: Money | null;
};
export type JourneyTag = 'cheapest' | 'fastest' | 'recommended';
export type JourneyReview = { tags: JourneyTag[]; warnings: string[] };

export type SearchResult = {
  status: 'ok' | 'no_results' | 'error';
  journeys: Journey[];
  /** Keyed by journey ID. */
  review: Record<string, JourneyReview>;
  no_results: {
    reason: 'budget' | 'max_stops' | 'no_connection';
    /** The direction that could not be served, if only one failed. */
    direction: 'outbound' | 'inbound' | null;
    closest_journey: Journey | null;
  } | null;
  alternative: {
    strategy: 'flexible_dates' | 'more_stops';
    description: string;
    journeys: Journey[];
    review: Record<string, JourneyReview>;
    request: unknown;
  } | null;
};

/**
 * A sight or a restaurant as the Places Service delivers it (OpenStreetMap,
 * Wikidata, Wikipedia). Everything except the name can be missing.
 */
export type PlaceInfo = {
  id: string;
  kind: 'sight' | 'restaurant' | 'accommodation';
  name: string;
  /** "museum", "attraction", "viewpoint", "restaurant", "hotel", "hostel" … */
  category?: string | null;
  coordinates?: Coordinates | null;
  /** From the point the search was centred on. */
  distance_m?: number | null;
  address?: string | null;
  description?: string | null;
  image_url?: string | null;
  wikipedia_url?: string | null;
  website?: string | null;
  phone?: string | null;
  /** In OpenStreetMap's notation, e.g. "Tu-Su 10:00-18:00". */
  opening_hours?: string | null;
  /** Whether it costs an entrance fee, and how much, if someone wrote it down. */
  fee?: boolean | null;
  charge?: string | null;
  cuisine?: string[];
  /** Sights: number of Wikipedia language editions with an article. */
  popularity?: number | null;
  /** Accommodation: the stars someone wrote down (1 to 5), if any. */
  stars?: number | null;
  /**
   * Accommodation: a link where the user can look up prices for the nights of
   * the trip. The data itself has no prices and no free rooms.
   */
  price_url?: string | null;
  sources?: string[];
};
/** A list of places the agent offered with an answer. */
export type PlaceSuggestions = {
  kind: 'sights' | 'restaurants' | 'accommodation';
  /**
   * The day of the stay the list is for, YYYY-MM-DD. Null for accommodation,
   * and for a list the user asked for without naming a day.
   */
  date: string | null;
  /** Accommodation: the kind that was asked for ("hotel", "hostel" …), null for all. */
  category?: string | null;
  /** HH:MM the user asked for, or null. */
  time: string | null;
  near: { label: string; latitude: number; longitude: number };
  /** How far around `near` was searched, if the search had a radius. */
  radius_km?: number | null;
  /** Where this list starts in everything that was found, and whether there is more. */
  offset?: number;
  total?: number | null;
  has_more?: boolean;
  places: PlaceInfo[];
};
/**
 * The ways the planner offers for one way of the trip, as a question with
 * answers to click. The answer that is planned is marked.
 */
export type WayChoice = {
  kind: 'access' | 'egress' | 'return_access' | 'return_egress';
  /** "Wie möchtest du zum Flughafen kommen?" */
  title: string;
  /** An honest hint, e.g. that a taxi is the better choice at night. */
  advice: string | null;
  options: {
    /** What a click sends: "option:2" for the second connection, "mode:taxi". */
    key: string;
    mode: 'transit' | 'taxi' | 'car' | 'walk';
    /** "03:15–04:00 Uhr · 45 min · ohne Umstieg · S9" */
    label: string;
    chosen: boolean;
  }[];
};
/** An entry in a day of the stay. */
export type DayItem = {
  date: string;
  /** HH:MM local time, or null if the user gave none. */
  start: string | null;
  end: string | null;
  kind: 'appointment' | 'sight' | 'restaurant';
  title: string;
  /** For an appointment: the place the user named, possibly without coordinates. */
  place: Partial<PlaceInfo>;
};

export type ChatMessage = {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  /** ISO 8601 timestamp in UTC. */
  created_at: string;
  result: SearchResult | null;
  /** Missing in answers of a backend without the Places Service. */
  suggestions?: PlaceSuggestions | null;
  /** Ways that were planned with this answer and can be changed by a click. */
  choices?: WayChoice[] | null;
};

export type ChatTurn = {
  user_message: ChatMessage | null;
  reply: ChatMessage;
  trip_state: TripState;
  missing_fields: string[];
};

/**
 * With only `fields` the turn has no user message; the agent still replies.
 * `selected_journey` is the ID of a connection of the last search result:
 * the user picked it by clicking it.
 */
export type ChatInput = {
  text?: string;
  fields?: TripFieldsInput & {
    selected_journey?: string;
    /** ID of a place of the last list of sights, restaurants or accommodation. */
    picked_place?: string;
    /**
     * The day the user has open in the plan, YYYY-MM-DD. A message that names
     * no day ("welche Restaurants gibt es?") is about this one.
     */
    selected_day?: string;
    /** Answers clicked in the question window of the ways: `{access: "mode:taxi"}`. */
    way_choices?: Record<string, string>;
    /**
     * A click in the plan: this day starts at the accommodation, or ends there.
     * Sent without a text; the backend writes the click into the chat in words.
     */
    day_ends?: { date: string; start?: DayEnd; end?: DayEnd };
    /**
     * A click in the plan on an entry of a day: give it a time, or remove it.
     * Sent without a text, like `day_ends`.
     */
    entry?:
      | { date: string; title: string; start: string; end?: string }
      | { date: string; title: string; remove: true };
  };
};
/** "stay": at the accommodation. "open": nothing is said, so no way is planned. */
export type DayEnd = 'stay' | 'open';

/** Where the user starts or stays, as the address search found it. */
export type TripPlace = {
  role: 'home' | 'accommodation';
  /** What the user wrote. */
  address: string;
  label: string;
  latitude: number;
  longitude: number;
  source: string;
  /** An accommodation picked from a list: what is known about it. Empty for a typed address. */
  info?: Partial<PlaceInfo>;
};
export type TripStop = {
  name: string;
  /** Airport code; null for stops, addresses and stations. */
  code: string | null;
  latitude: number;
  longitude: number;
};
export type TripLegMode = 'flight' | 'walk' | 'transit' | 'taxi' | 'car';
/** One section of a route without a change. */
export type TripLeg = {
  mode: TripLegMode;
  /** For public transport: "subway", "bus", "regional_rail" … */
  vehicle: string | null;
  origin: TripStop;
  destination: TripStop;
  /** ISO local time with offset. */
  departure: string;
  arrival: string;
  operator: string | null;
  /** Flight number or line. */
  number: string | null;
  distance_km: number | null;
  /** Points [latitude, longitude] of the line on the map; empty for flights. */
  geometry: [number, number][];
};
/**
 * access: home → airport, main: the flight, egress: airport → accommodation;
 * for a round trip the same back: return_access, return, return_egress.
 */
export type TripRouteKind =
  | 'access'
  | 'main'
  | 'egress'
  | 'return_access'
  | 'return'
  | 'return_egress';
/** The ways to and from an airport. */
export type TripWayKind = 'access' | 'egress' | 'return_access' | 'return_egress';
export type StoredRoute = {
  kind: TripRouteKind;
  /** A stale route belongs to an earlier flight and is planned again. */
  state: 'chosen' | 'stale';
  mode: 'flight' | 'transit' | 'taxi' | 'car' | 'walk';
  journey_id: string | null;
  /** True if the times are computed from the distance, not from a timetable. */
  is_estimate: boolean;
  source: string;
  price: Money | null;
  is_price_estimate: boolean;
  booking_url: string | null;
  departure: string;
  arrival: string;
  duration_minutes: number;
  /** Changes on the way, and minutes on foot. */
  transfers: number;
  walk_minutes: number;
  legs: TripLeg[];
  /** Only for a taxi: how to get one. Information, nothing is booked here. */
  contacts?: TaxiContact[];
};
/**
 * A way between two entries of a day at the destination (or from and to the
 * accommodation): on foot or by public transport.
 */
export type DayWay = Omit<StoredRoute, 'kind'> & {
  kind: 'day';
  date: string;
  /** Index of the entry of that day the way leads to; null: back to the accommodation. */
  position: number | null;
  from: string;
  to: string;
  /** Minutes the way starts before the entry before it ends; null if it fits. */
  conflict_minutes: number | null;
};
/** A local taxi service (`local`) or a ride app that works in many cities (`app`). */
export type TaxiContact = {
  name: string;
  phone: string | null;
  url: string;
  kind: 'local' | 'app';
};
/** The trip from door to door, as stored for a planning session. */
export type TripItinerary = {
  /** "empty" until a connection is chosen. */
  status: 'empty' | 'planned';
  title: string | null;
  places: { home: TripPlace | null; accommodation: TripPlace | null };
  modes: Partial<Record<TripWayKind, string>>;
  /** In travel order: access, main, egress, return_access, return, return_egress. */
  routes: StoredRoute[];
  /** The ways the user can choose from: public transport first, then a taxi. */
  options: Partial<Record<TripWayKind, StoredRoute[]>>;
  /** What the user does on the days of the stay, ordered by day and time. */
  items?: DayItem[];
  /** The ways between the entries of a day, per date (YYYY-MM-DD). */
  day_ways?: Record<string, DayWay[]>;
  /**
   * For every day with entries: whether it starts and ends at the
   * accommodation. Nothing is assumed: "open" until the user says so (the day
   * of arrival starts there, the day of the flight home ends there).
   */
  day_ends?: Record<string, { start: DayEnd; end: DayEnd }>;
  /**
   * Every way to or from an airport that has more than one answer, as it is
   * planned right now. The chat pins these as questions.
   */
  way_choices?: WayChoice[];
  airport_buffer_minutes: number;
  /** Everything that has a price; `unpriced` names the routes without one. */
  total_price:
    | (Money & { is_estimate: boolean; unpriced: TripRouteKind[] })
    | null;
};

/**
 * - `unreachable`: no answer from Django (connection failed, or the proxy or
 *   gateway responded with a server error instead).
 * - `unavailable`: Django answered 503, e.g. because the database is down.
 * - `http`: Django or the server rejected the request with another status.
 */
export type ApiErrorKind = 'unreachable' | 'unavailable' | 'http';

/* ── The agentic mode (backend/agentic) ─────────────────────────────────── */

export type AgentPrice = { amount: number; currency: string };

/** One part of a proposed trip, or a local way: always from a tool result. */
export type AgentSection = {
  kind: string;
  label: string;
  /** Times, durations and prices are estimates, not from a timetable or an offer. */
  is_estimate: boolean;
  /** Invented demo data (stand-in flights, sample places, stand-in addresses). */
  demo_data: boolean;
  price: AgentPrice | null;
  source: string | string[] | null;
  departure?: string;
  arrival?: string;
  mode?: string;
  detail?: string;
  duration_minutes?: number;
  flight_id?: string;
  nights?: number;
  place?: AgentPlace;
  id?: string;
};

export type AgentPlace = {
  id: string;
  name: string | null;
  kind: string | null;
  category: string | null;
  stars: number | null;
  address: string | null;
  distance_m: number | null;
  website: string | null;
  coordinates: Coordinates | null;
  demo_data: boolean;
};

export type AgentProposal = {
  task: 'trip' | 'local_way' | 'places';
  title: string;
  summary: string;
  /** "model": the model's text, its numbers checked against the tool results; "code": written by the backend. */
  summary_source: 'model' | 'code';
  sections: AgentSection[];
  ways: AgentSection[];
  places: AgentPlace[];
  costs: {
    currency: string;
    known_total: number;
    estimated_share: number;
    unpriced: string[];
  } | null;
  budget: {
    limit: number;
    currency: string;
    status: 'within' | 'over' | 'unknown';
    remaining: number;
  } | null;
  flags: {
    estimates: string[];
    demo_data: string[];
    missing: string[];
    unavailable: string[];
    not_found: string[];
    not_planned: string[];
  };
  open_points: string[];
  /** Always says that nothing is booked. */
  booking: string;
  run?: AgentRunSummary;
};

export type AgentRunSummary = {
  model_calls: number;
  tool_calls: number;
  specialist_calls: number;
  duration_ms: number;
  /** Tokens of all model calls, as the provider reports them; missing in replies stored before they were counted. */
  input_tokens?: number;
  output_tokens?: number;
  stops: string[];
};

export type AgentQuestion = { field: string; question: string };

export type AgentMessage = {
  id: string;
  role: 'user' | 'assistant';
  kind: 'text' | 'questions' | 'proposal';
  content: string;
  questions: AgentQuestion[] | null;
  proposal: AgentProposal | null;
  /** ISO 8601 timestamp in UTC. */
  created_at: string;
};

export type AgentConversation = {
  id: string;
  created_at: string;
  messages: AgentMessage[];
  /** The turn being answered now, e.g. after a reload of the page. */
  running_turn: AgentTurn | null;
};

/** One line of a turn's progress: what it started, `ms` after the turn began. */
export type AgentStep = { ms: number; text: string };

export type AgentTurnResult = {
  user_message: AgentMessage;
  reply: AgentMessage;
};

/**
 * One message being answered in the background (backend/agentic/turns.py).
 * Asked for until it is `done` (then `result` holds the two new messages) or
 * `failed` (then `error` says why; nothing was stored).
 */
export type AgentTurn = {
  id: string;
  status: 'running' | 'done' | 'failed';
  text: string;
  steps: AgentStep[];
  /** `agent_unavailable` (the model did not answer), `turn_lost` (server restarted) or `internal_error`. */
  error: { code: string; message: string } | null;
  created_at: string;
  finished_at: string | null;
  result: AgentTurnResult | null;
};

export class ApiError extends Error {
  readonly kind: ApiErrorKind;
  readonly status: number | null;
  readonly code: string;
  readonly fields: FieldErrors;

  constructor(options: {
    kind: ApiErrorKind;
    status: number | null;
    code: string;
    message: string;
    fields?: FieldErrors;
  }) {
    super(options.message);
    this.name = 'ApiError';
    this.kind = options.kind;
    this.status = options.status;
    this.code = options.code;
    this.fields = options.fields ?? {};
  }
}

/**
 * Field errors of a nested object. A chat turn with invalid `fields` answers
 * with `error.fields.fields = { <fieldName>: [reason] }`; this returns that
 * inner map for `name = 'fields'`.
 */
export function nestedFieldErrors(error: ApiError, name: string): FieldErrors {
  const nested: unknown = (error.fields as Record<string, unknown>)[name];
  if (typeof nested !== 'object' || nested === null || Array.isArray(nested))
    return {};
  const result: FieldErrors = {};
  for (const [key, value] of Object.entries(nested)) {
    const reasons = (Array.isArray(value) ? value : [value]).filter(
      (reason): reason is string => typeof reason === 'string',
    );
    if (reasons.length > 0) result[key] = reasons;
  }
  return result;
}

type ErrorBody = {
  error: { code: string; message: string; fields?: FieldErrors };
};

function isErrorBody(value: unknown): value is ErrorBody {
  if (typeof value !== 'object' || value === null || !('error' in value))
    return false;
  const { error } = value as { error: unknown };
  return (
    typeof error === 'object' &&
    error !== null &&
    typeof (error as { code?: unknown }).code === 'string' &&
    typeof (error as { message?: unknown }).message === 'string'
  );
}

const unreachableMessage = 'The backend could not be reached.';

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: {
        Accept: 'application/json',
        ...(init.body === undefined
          ? {}
          : { 'Content-Type': 'application/json' }),
      },
    });
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new ApiError({
      kind: 'unreachable',
      status: null,
      code: 'backend_unreachable',
      message: unreachableMessage,
    });
  }

  const body: unknown = await response.json().catch(() => undefined);

  if (response.ok) {
    if (body === undefined)
      throw new ApiError({
        kind: 'http',
        status: response.status,
        code: 'invalid_response',
        message: 'The backend sent a response that is not valid JSON.',
      });
    return body as T;
  }

  if (isErrorBody(body))
    throw new ApiError({
      kind: response.status === 503 ? 'unavailable' : 'http',
      status: response.status,
      code: body.error.code,
      message: body.error.message,
      fields: body.error.fields,
    });

  if (response.status >= 500)
    throw new ApiError({
      kind: 'unreachable',
      status: response.status,
      code: 'backend_unreachable',
      message: unreachableMessage,
    });

  throw new ApiError({
    kind: 'http',
    status: response.status,
    code: 'http_error',
    message: `The request failed with HTTP ${response.status}.`,
  });
}

export const backend = {
  health: (signal?: AbortSignal) =>
    request<HealthStatus>('/health/', { signal }),

  createPlanningSession: (title: string, signal?: AbortSignal) =>
    request<PlanningSession>('/planning-sessions/', {
      method: 'POST',
      body: JSON.stringify({ title }),
      signal,
    }),

  getPlanningSession: (id: string, signal?: AbortSignal) =>
    request<PlanningSession>(
      `/planning-sessions/${encodeURIComponent(id)}/`,
      { signal },
    ),

  sendMessage: (sessionId: string, input: ChatInput, signal?: AbortSignal) =>
    request<ChatTurn>(
      `/planning-sessions/${encodeURIComponent(sessionId)}/messages/`,
      { method: 'POST', body: JSON.stringify(input), signal },
    ),

  /** Messages of a session, oldest first. */
  listMessages: (sessionId: string, page?: number, signal?: AbortSignal) =>
    request<Paginated<ChatMessage>>(
      `/planning-sessions/${encodeURIComponent(sessionId)}/messages/${
        page === undefined ? '' : `?page=${page}`
      }`,
      { signal },
    ),

  /** Trip data the planner knows so far, e.g. to fill the form on load. */
  getTripState: (sessionId: string, signal?: AbortSignal) =>
    request<TripStateResponse>(
      `/planning-sessions/${encodeURIComponent(sessionId)}/trip-state/`,
      { signal },
    ),

  /** The stored trip from door to door: chosen flight, addresses, ways. */
  getItinerary: (sessionId: string, signal?: AbortSignal) =>
    request<TripItinerary>(
      `/planning-sessions/${encodeURIComponent(sessionId)}/itinerary/`,
      { signal },
    ),

  /**
   * Cities with flight data, all in one page, sorted by country and name.
   * Answers 503 while the journey planner is unreachable.
   */
  listPlaces: (signal?: AbortSignal) =>
    request<Paginated<Place>>('/places/', { signal }),

  /** A conversation of the agentic mode (backend/agentic). */
  createAgentConversation: (signal?: AbortSignal) =>
    request<AgentConversation>('/agent-conversations/', {
      method: 'POST',
      body: JSON.stringify({}),
      signal,
    }),

  getAgentConversation: (id: string, signal?: AbortSignal) =>
    request<AgentConversation>(
      `/agent-conversations/${encodeURIComponent(id)}/`,
      { signal },
    ),

  /**
   * Starts one turn of the agentic mode and answers at once (202) with the
   * running turn; ask for it with `getAgentTurn` until it is done (up to about
   * two minutes). Answers 503 `agent_unavailable` without a tool-capable
   * model, 503 `agent_busy` while the server runs as many turns as it may, and
   * 409 `conversation_busy` while another message of this conversation runs.
   */
  sendAgentMessage: (id: string, text: string, signal?: AbortSignal) =>
    request<AgentTurn>(
      `/agent-conversations/${encodeURIComponent(id)}/messages/`,
      { method: 'POST', body: JSON.stringify({ text }), signal },
    ),

  getAgentTurn: (id: string, turnId: string, signal?: AbortSignal) =>
    request<AgentTurn>(
      `/agent-conversations/${encodeURIComponent(id)}/turns/${encodeURIComponent(turnId)}/`,
      { signal },
    ),

  listReferenceCases: (query: ReferenceCaseQuery = {}, signal?: AbortSignal) => {
    const params = new URLSearchParams();
    for (const [name, value] of Object.entries(query))
      if (value !== undefined) params.set(name, String(value));
    const search = params.toString();
    return request<Paginated<ReferenceCaseSummary>>(
      `/reference-cases/${search ? `?${search}` : ''}`,
      { signal },
    );
  },
};
