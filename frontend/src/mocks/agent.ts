import { delay, http, HttpResponse } from 'msw';
import { API_BASE } from '../api/client';
import type { AgentConversation, AgentMessage, AgentProposal, AgentTurn } from '../api/client';

/**
 * The agentic mode's API (backend/agentic) for tests and the mock dev server.
 *
 * - `questions-then-proposal`: the first message is answered with questions, every further one with a proposal.
 * - `proposal`: every message is answered with a proposal.
 * - `unavailable`: no tool-capable model (503 agent_unavailable).
 * - `failing`: the turn starts, then fails (the model's rate limit); nothing is stored.
 * - `broken`: a proposal the view cannot show (to test that a failure stays in the agentic mode).
 *
 * A message starts a turn (202); asking for it shows one more step each time until it is done.
 */
export type AgentScenario = 'questions-then-proposal' | 'proposal' | 'unavailable' | 'failing' | 'broken';

const createdAt = '2026-12-08T12:00:00Z';

/** Shaped like a live run (Gemini, Transitous) with demo flights and a sample hotel. */
export const sampleProposal: AgentProposal = {
  task: 'trip',
  title: 'Berlin → Lissabon · 17.12.2026 – 21.12.2026 · 2 Personen',
  summary:
    'Flüge mit Umstieg und das Hotel Beispiel nahe der Rua Augusta; die Wege fahren Sie mit Bus und Bahn.',
  summary_source: 'model',
  sections: [
    {
      kind: 'access', label: 'Weg zum Flughafen', is_estimate: false, demo_data: false, price: null,
      source: 'transitous', departure: '2026-12-17T03:42:00+01:00', arrival: '2026-12-17T04:41:00+01:00',
      mode: 'transit', detail: 'Nahverkehr · 59 min · S41, RB24 · 1 Umstieg', duration_minutes: 59,
    },
    {
      kind: 'outbound', label: 'Hinflug', is_estimate: false, demo_data: true,
      price: { amount: 238, currency: 'EUR' }, source: ['dummy'], departure: '2026-12-17T07:05:00+01:00',
      arrival: '2026-12-17T10:45:00+00:00', mode: 'flight', detail: 'BER → LIS · 1 Umstieg · Example Air',
      flight_id: 'F4',
    },
    {
      kind: 'egress', label: 'Weg vom Flughafen zur Unterkunft', is_estimate: true, demo_data: false, price: null,
      source: 'estimate', departure: '2026-12-17T11:15:00+00:00', arrival: '2026-12-17T11:50:00+00:00',
      mode: 'transit', detail: 'Nahverkehr · 35 min', duration_minutes: 35,
    },
    {
      kind: 'stay', label: 'Unterkunft', is_estimate: false, demo_data: true, price: null, source: null, nights: 4,
      detail: 'Hotel Beispiel · 4 Sterne · Beispielstraße 1 · 4 Nächte',
    },
  ],
  ways: [],
  places: [],
  costs: { currency: 'EUR', known_total: 513.8, estimated_share: 0, unpriced: ['Weg zum Flughafen', 'Unterkunft'] },
  budget: { limit: 1500, currency: 'EUR', status: 'unknown', remaining: 986.2 },
  flags: {
    estimates: ['Weg vom Flughafen zur Unterkunft'],
    demo_data: ['Hinflug', 'Unterkunft'],
    missing: [],
    unavailable: ['Fahrplan: The timetable could not be reached.'],
    not_found: [],
    not_planned: [],
  },
  open_points: ['Preis der Unterkunft unbekannt'],
  booking: 'Nur ein Vorschlag: Es ist nichts gebucht, reserviert oder bezahlt.',
  run: {
    model_calls: 12, tool_calls: 5, specialist_calls: 2, duration_ms: 34500, input_tokens: 41250,
    output_tokens: 1873, stops: [],
  },
};

const questionsText =
  'Damit ich planen kann, fehlen mir noch ein paar Angaben:\n- Von welcher Stadt aus startest du?\n'
  + '- Wie viele Personen reisen?\nDu kannst alles in einer Nachricht beantworten.';

/** The steps of a planning turn, as the backend names them (agentic/turns.py). */
export const proposalSteps = [
  'Nachricht lesen',
  'Orchestrator plant die Anfrage',
  'Flug-Spezialist beauftragt',
  'Flüge suchen: Berlin → Lissabon',
  'Orts-Spezialist beauftragt',
  'Unterkünfte suchen',
  'Routenrechner: Reise von Tür zu Tür',
  'Vorschlag aus den geprüften Ergebnissen zusammenstellen',
];

const notFound = () =>
  HttpResponse.json({ error: { code: 'not_found', message: 'Not found.' } }, { status: 404 });

/**
 * `pollsUntilDone`: how often a turn is asked for while it still runs (each
 * time with one more step) before it is done; 0 answers the POST with the
 * finished turn already.
 */
export function createAgentHandlers({
  scenario = 'questions-then-proposal',
  responseDelay = 0,
  pollsUntilDone = 1,
}: { scenario?: AgentScenario; responseDelay?: number; pollsUntilDone?: number } = {}) {
  const api = `*${API_BASE}/agent-conversations`;
  const conversations: Record<string, AgentConversation> = {};
  const turns: Record<string, { conversation: string; turn: AgentTurn; polls: number; steps: string[] }> = {};
  /** What each message request sent: conversation id and text. */
  const sent: { id: string; text: string }[] = [];
  let counter = 0;
  const nextId = () => `00000000-0000-4000-9000-${(++counter).toString(16).padStart(12, '0')}`;

  const message = (fields: Partial<AgentMessage> & Pick<AgentMessage, 'role' | 'content'>): AgentMessage => ({
    id: nextId(), kind: 'text', questions: null, proposal: null, created_at: createdAt, ...fields,
  });

  /** The turn after one more poll: one step further, or finished. */
  function advance(entry: (typeof turns)[string]) {
    const { turn } = entry;
    if (turn.status !== 'running') return;
    entry.polls -= 1;
    const shown = entry.polls > 0 ? Math.min(entry.steps.length, turn.steps.length + 1) : entry.steps.length;
    turn.steps = entry.steps.slice(0, shown).map((text, index) => ({ ms: index * 1500, text }));
    if (entry.polls > 0) return;
    turn.finished_at = createdAt;
    const conversation = conversations[entry.conversation];
    if (scenario === 'failing') {
      turn.status = 'failed';
      turn.error = {
        code: 'agent_unavailable',
        message: 'Das Sprachmodell nimmt gerade keine weiteren Anfragen an (Rate-Limit). '
          + 'Bitte versuch es in einer Minute noch einmal.',
      };
      return;
    }
    const user = message({ role: 'user', content: turn.text });
    const asks = scenario === 'questions-then-proposal' && conversation.messages.length === 0;
    const proposal =
      scenario === 'broken' ? ({ ...sampleProposal, flags: undefined } as unknown as AgentProposal) : sampleProposal;
    const reply = asks
      ? message({
          role: 'assistant', kind: 'questions', content: questionsText,
          questions: [
            { field: 'origin', question: 'Von welcher Stadt aus startest du?' },
            { field: 'travelers', question: 'Wie viele Personen reisen?' },
          ],
        })
      : message({ role: 'assistant', kind: 'proposal', content: proposal.summary, proposal });
    conversation.messages.push(user, reply);
    turn.status = 'done';
    turn.result = { user_message: user, reply };
  }

  const runningTurn = (conversation: string) =>
    Object.values(turns).find((entry) => entry.conversation === conversation && entry.turn.status === 'running')
      ?.turn ?? null;

  const handlers = [
    http.post(`${api}/`, () => {
      const conversation: AgentConversation = {
        id: nextId(), created_at: createdAt, messages: [], running_turn: null,
      };
      conversations[conversation.id] = conversation;
      return HttpResponse.json(conversation, { status: 201 });
    }),
    http.get<{ id: string }>(`${api}/:id/`, ({ params }) => {
      const conversation = conversations[params.id];
      if (!conversation) return notFound();
      return HttpResponse.json({ ...conversation, running_turn: runningTurn(params.id) });
    }),
    http.post<{ id: string }>(`${api}/:id/messages/`, async ({ params, request }) => {
      const { text } = (await request.json()) as { text: string };
      sent.push({ id: params.id, text });
      if (responseDelay) await delay(responseDelay);
      const conversation = conversations[params.id];
      if (!conversation) return notFound();
      if (scenario === 'unavailable')
        return HttpResponse.json(
          { error: { code: 'agent_unavailable', message: 'Der agentische Modus braucht ein Sprachmodell.' } },
          { status: 503 },
        );
      if (runningTurn(params.id))
        return HttpResponse.json(
          { error: { code: 'conversation_busy', message: 'Diese Unterhaltung beantwortet gerade eine andere Nachricht.' } },
          { status: 409 },
        );
      const asks = scenario === 'questions-then-proposal' && conversation.messages.length === 0;
      const turn: AgentTurn = {
        id: nextId(), status: 'running', text, steps: [{ ms: 0, text: 'Nachricht lesen' }], error: null,
        created_at: createdAt, finished_at: null, result: null,
      };
      const entry = { conversation: params.id, turn, polls: pollsUntilDone + 1, steps: asks ? ['Nachricht lesen'] : proposalSteps };
      turns[turn.id] = entry;
      advance(entry);
      return HttpResponse.json(turn, { status: 202 });
    }),
    http.get<{ id: string; turnId: string }>(`${api}/:id/turns/:turnId/`, async ({ params }) => {
      if (responseDelay) await delay(responseDelay);
      const entry = turns[params.turnId];
      if (!entry || entry.conversation !== params.id) return notFound();
      advance(entry);
      return HttpResponse.json(entry.turn);
    }),
  ];
  return { handlers, sent };
}
