import { delay, http, HttpResponse } from 'msw';
import { API_BASE } from '../api/client';
import type { AgentConversation, AgentMessage, AgentProposal, AgentTurn } from '../api/client';

/**
 * The agentic mode's API (backend/agentic) for tests and the mock dev server.
 *
 * - `questions-then-proposal`: the first message is answered with questions, every further one with a proposal.
 * - `proposal`: every message is answered with a proposal.
 * - `unavailable`: no tool-capable model (503 agent_unavailable).
 * - `broken`: a proposal the view cannot show (to test that a failure stays in the agentic mode).
 */
export type AgentScenario = 'questions-then-proposal' | 'proposal' | 'unavailable' | 'broken';

const createdAt = '2026-12-08T12:00:00Z';

/** Shaped like a live run (Gemini, Transitous) with demo flights and a sample hotel. */
export const sampleProposal: AgentProposal = {
  task: 'trip',
  title: 'Berlin → Lissabon · 17.12.2026 – 21.12.2026 · 2 Personen',
  summary:
    'Flüge mit Umstieg für 513,80 € und das Hotel Beispiel nahe der Rua Augusta; die Wege fahren Sie mit Bus und Bahn.',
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
  run: { model_calls: 12, tool_calls: 5, specialist_calls: 2, duration_ms: 34500, stops: [] },
};

const questionsText =
  'Damit ich planen kann, fehlen mir noch ein paar Angaben:\n- Von welcher Stadt aus startest du?\n'
  + '- Wie viele Personen reisen?\nDu kannst alles in einer Nachricht beantworten.';

export function createAgentHandlers({
  scenario = 'questions-then-proposal',
  responseDelay = 0,
}: { scenario?: AgentScenario; responseDelay?: number } = {}) {
  const api = `*${API_BASE}/agent-conversations`;
  const conversations: Record<string, AgentConversation> = {};
  /** What each message request sent: conversation id and text. */
  const sent: { id: string; text: string }[] = [];
  let counter = 0;
  const nextId = () => `00000000-0000-4000-9000-${(++counter).toString(16).padStart(12, '0')}`;

  const message = (fields: Partial<AgentMessage> & Pick<AgentMessage, 'role' | 'content'>): AgentMessage => ({
    id: nextId(), kind: 'text', questions: null, proposal: null, created_at: createdAt, ...fields,
  });

  const handlers = [
    http.post(`${api}/`, () => {
      const conversation: AgentConversation = { id: nextId(), created_at: createdAt, messages: [] };
      conversations[conversation.id] = conversation;
      return HttpResponse.json(conversation, { status: 201 });
    }),
    http.get<{ id: string }>(`${api}/:id/`, ({ params }) => {
      const conversation = conversations[params.id];
      if (!conversation)
        return HttpResponse.json({ error: { code: 'not_found', message: 'Not found.' } }, { status: 404 });
      return HttpResponse.json(conversation);
    }),
    http.post<{ id: string }>(`${api}/:id/messages/`, async ({ params, request }) => {
      const { text } = (await request.json()) as { text: string };
      sent.push({ id: params.id, text });
      if (responseDelay) await delay(responseDelay);
      const conversation = conversations[params.id];
      if (!conversation)
        return HttpResponse.json({ error: { code: 'not_found', message: 'Not found.' } }, { status: 404 });
      if (scenario === 'unavailable')
        return HttpResponse.json(
          { error: { code: 'agent_unavailable', message: 'Der agentische Modus braucht ein Sprachmodell.' } },
          { status: 503 },
        );
      const user = message({ role: 'user', content: text });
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
      const turn: AgentTurn = { user_message: user, reply };
      return HttpResponse.json(turn, { status: 201 });
    }),
  ];
  return { handlers, sent };
}
