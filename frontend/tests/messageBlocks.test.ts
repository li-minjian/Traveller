import { describe, expect, it } from 'vitest';
import { aroundResults, parseMessage } from '../src/features/chat/messageBlocks';
import { clampColumns } from '../src/features/chat/useColumns';

// Answers as the backend writes them (backend/agent/texts.py).
const WAYS = [
  'Danke, ich habe deine Adresse gespeichert und den Weg zum Flughafen geplant:',
  'Start: Kollwitzplatz, Berlin, Deutschland',
  'Zum Flughafen gibt es diese Möglichkeiten:',
  '   1. 02:59–04:09 Uhr · 1 h 10 min · ohne Umstieg · 30 min zu Fuß · S9',
  '   2. 02:46–04:06 Uhr · 1 h 20 min · 2 Umstiege · 17 min zu Fuß · N40, N6, N7X',
  '   Taxi: 03:25–04:10 Uhr · 45 min · etwa 67,00 € insgesamt (geschätzt)',
  'Ehrlich gesagt würde ich hier ein Taxi nehmen: die Fahrt liegt mitten in der Nacht.',
  'Eingeplant ist Möglichkeit 1. Sag „Taxi“ oder zum Beispiel „Variante 2“, wenn du es anders möchtest.',
  'Wo übernachtest du in München? Mit der Adresse plane ich den Weg vom Flughafen dorthin.',
].join('\n');

const SEARCH = [
  'Für deinen Hin- und Rückflug von Berlin nach München habe ich zwei Optionen gefunden:',
  '1. 543,00 € pro Person für Hin- und Rückflug · Empfehlung',
  '   Hin: 270,00 € pro Person · 1 h 10 min · direkt · ab 01.12.2026 06:10 Uhr',
  '   Zurück: 273,00 € pro Person · 1 h 10 min · direkt · ab 04.12.2026 21:30 Uhr',
  '   Achtung: nur 35 min Umsteigezeit',
  '2. 610,00 € pro Person für Hin- und Rückflug',
  'Welche Verbindung möchtest du nehmen?',
].join('\n');

describe('parseMessage', () => {
  it('lays out the ways to choose from', () => {
    const blocks = parseMessage(WAYS);
    expect(blocks.map((block) => block.kind)).toEqual([
      'text', 'fact', 'options', 'tip', 'text', 'question',
    ]);
    expect(blocks[1]).toEqual({
      kind: 'fact', label: 'Start', value: 'Kollwitzplatz, Berlin, Deutschland', details: [],
    });
    const list = blocks[2];
    if (list.kind !== 'options') throw new Error('expected a list');
    expect(list.title).toBe('Zum Flughafen gibt es diese Möglichkeiten');
    expect(list.items.map((item) => [item.number, item.label, item.main])).toEqual([
      [1, null, '02:59–04:09 Uhr'],
      [2, null, '02:46–04:06 Uhr'],
      [null, 'Taxi', '03:25–04:10 Uhr'],
    ]);
    expect(list.items[0].parts).toEqual(['1 h 10 min', 'ohne Umstieg', '30 min zu Fuß', 'S9']);
    expect(blocks[3]).toMatchObject({ kind: 'tip' });
  });

  it('keeps the lines below a connection with it and sets the question apart', () => {
    const blocks = parseMessage(SEARCH);
    expect(blocks.map((block) => block.kind)).toEqual(['text', 'options', 'question']);
    const list = blocks[1];
    if (list.kind !== 'options') throw new Error('expected a list');
    // The sentence before the list is a sentence, not a heading.
    expect(list.title).toBeNull();
    expect(list.items).toHaveLength(2);
    expect(list.items[0].notes).toEqual([
      { label: 'Hin', text: '270,00 € pro Person · 1 h 10 min · direkt · ab 01.12.2026 06:10 Uhr', warning: false },
      { label: 'Zurück', text: '273,00 € pro Person · 1 h 10 min · direkt · ab 04.12.2026 21:30 Uhr', warning: false },
      { label: 'Achtung', text: 'nur 35 min Umsteigezeit', warning: true },
    ]);
  });

  it('puts the legs of a way under its fact', () => {
    const blocks = parseMessage([
      'Alles klar:',
      'Weg zum Flughafen (Bahn und Bus): 08:31–09:13 Uhr, 42 min',
      '   08:31 Fußweg bis S+U Alexanderplatz',
      '   08:33 RE2 bis S Ostkreuz',
      'Bestell das Taxi rechtzeitig vor.',
    ].join('\n'));
    expect(blocks[1]).toEqual({
      kind: 'fact',
      label: 'Weg zum Flughafen (Bahn und Bus)',
      value: '08:31–09:13 Uhr, 42 min',
      details: ['08:31 Fußweg bis S+U Alexanderplatz', '08:33 RE2 bis S Ostkreuz'],
    });
    expect(blocks[2].kind).toBe('tip');
  });

  it('keeps the facts of a chosen flight as rows under its route', () => {
    const blocks = parseMessage(
      [
        'Prima, ich habe den Flug gespeichert:',
        'Flug: Berlin Brandenburg Airport (BER) → Munich Airport (MUC)',
        '   Datum: Montag, 07.12.2026',
        '   Zeit: 13:00–14:10 Uhr · direkt',
        '   Preis: 202,00 € pro Person (Schätzpreis)',
        '   Am Flughafen: spätestens 11:00 Uhr',
        'Rückflug: Munich Airport (MUC) → Berlin Brandenburg Airport (BER)',
        '   Datum: Sonntag, 13.12.2026',
        '   Zeit: 11:00–12:10 Uhr · direkt',
        'Von wo startest du in Berlin?',
      ].join('\n'),
    );
    expect(blocks.map((block) => block.kind)).toEqual(['text', 'fact', 'fact', 'question']);
    const [out, back] = blocks.filter((block) => block.kind === 'fact');
    expect([out.label, out.value]).toEqual(['Flug', 'Berlin Brandenburg Airport (BER) → Munich Airport (MUC)']);
    expect(out.details).toEqual([
      'Datum: Montag, 07.12.2026',
      'Zeit: 13:00–14:10 Uhr · direkt',
      'Preis: 202,00 € pro Person (Schätzpreis)',
      'Am Flughafen: spätestens 11:00 Uhr',
    ]);
    expect(back.details).toHaveLength(2);
  });

  it('lays out the ways back, a changed day and its ways', () => {
    const blocks = parseMessage(
      [
        'Gern, hier ist das für deinen Tag:',
        'Verschoben: Aqui há Peixe · jetzt Samstag, 22.05., 20:00–21:30 Uhr (vorher Samstag, 22.05., 19:00–20:30 Uhr)',
        '   Achtung: Dein Rückflug geht um 05:45 Uhr, um 03:00 Uhr musst du los zum Flughafen.',
        'Gestrichen: Samstag, 22.05. · Miradouro de Santa Luzia',
        'Wege am Samstag, 22.05.: 2 Wege geplant',
        '   09:48–10:00 Uhr · Unterkunft → Kongresszentrum · zu Fuß · 12 min',
        '   Achtung: Dafür müsstest du schon um 17:50 Uhr los, 10 min bevor der Eintrag davor endet.',
        'Rückweg zum Flughafen (Taxi): am 27.05. 03:15–03:45 Uhr, 30 min, etwa 61,00 € insgesamt (geschätzt)',
        'Rückweg nach Hause (Bahn und Bus): am 27.05. 16:05–16:50 Uhr, 45 min',
        '   16:05 S9 bis Florastraße 10',
      ].join('\n'),
    );
    expect(blocks.map((block) => block.kind)).toEqual(['text', 'fact', 'fact', 'fact', 'fact', 'fact']);
    const facts = blocks.filter((block) => block.kind === 'fact');
    expect(facts.map((fact) => fact.label)).toEqual([
      'Verschoben',
      'Gestrichen',
      'Wege am Samstag, 22.05.',
      'Rückweg zum Flughafen (Taxi)',
      'Rückweg nach Hause (Bahn und Bus)',
    ]);
    // The warning stays with the entry it belongs to.
    expect(facts[0].details).toEqual([
      'Achtung: Dein Rückflug geht um 05:45 Uhr, um 03:00 Uhr musst du los zum Flughafen.',
    ]);
    expect(facts[2].value).toBe('2 Wege geplant');
    expect(facts[2].details).toHaveLength(2);
    expect(facts[4].details).toEqual(['16:05 S9 bis Florastraße 10']);
  });

  it('lists the day the user wants to rework and sets the hint apart', () => {
    const blocks = parseMessage(
      [
        'Gern, hier ist das für deinen Tag:',
        'Dein Plan für Samstag, 22.05.:',
        '1. Konferenz (Kongresszentrum) · 10:00–18:00 Uhr',
        '2. Aqui há Peixe · 19:00–20:30 Uhr',
        'Sag mir, was ich ändern soll, zum Beispiel „streich Nummer 2“. Du kannst auch nach weiteren Orten fragen.',
      ].join('\n'),
    );
    expect(blocks.map((block) => block.kind)).toEqual(['text', 'options', 'text']);
    const list = blocks[1];
    expect(list.kind === 'options' && [list.title, list.items.length]).toEqual([
      'Dein Plan für Samstag, 22.05.',
      2,
    ]);
  });

  it('leaves ordinary sentences alone, also with a colon or a question', () => {
    expect(parseMessage('Von wo möchtest du starten?')).toEqual([
      { kind: 'text', text: 'Von wo möchtest du starten?' },
    ]);
    expect(parseMessage('Kurz gesagt: das geht. Noch etwas?')).toEqual([
      { kind: 'text', text: 'Kurz gesagt: das geht. Noch etwas?' },
    ]);
    expect(parseMessage('')).toEqual([]);
  });

  it('drops nothing: every line of the answer ends up in a block', () => {
    const text = JSON.stringify(parseMessage(WAYS + '\n' + SEARCH));
    for (const piece of ['Kollwitzplatz', 'N40, N6, N7X', '67,00 €', 'Variante 2', '610,00 €', 'Umsteigezeit'])
      expect(text).toContain(piece);
  });
});

describe('aroundResults', () => {
  it('lets the result cards take the place of the list of connections', () => {
    const { before, after } = aroundResults(parseMessage(SEARCH));
    expect(before.map((block) => block.kind)).toEqual(['text']);
    expect(after.map((block) => block.kind)).toEqual(['question']);
  });

  it('keeps an indented list of ways, which has no cards', () => {
    const blocks = parseMessage(WAYS);
    expect(aroundResults(blocks)).toEqual({ before: blocks, after: [] });
  });
});

describe('clampColumns', () => {
  it('keeps every column at least as wide as its minimum', () => {
    // 1600 px wide: chat at least 290, plan 360, map 300.
    expect(clampColumns({ chat: 0.05, plan: 0.38 }, 'chat', 1600).chat).toBeCloseTo(290 / 1600);
    const wide = clampColumns({ chat: 0.9, plan: 0.38 }, 'chat', 1600);
    expect(wide.chat).toBeCloseTo(1 - 660 / 1600);
    expect(wide.plan).toBeCloseTo(360 / 1600);
    const plan = clampColumns({ chat: 0.26, plan: 0.9 }, 'plan', 1600);
    expect(plan).toEqual({ chat: 0.26, plan: 1 - 0.26 - 300 / 1600 });
  });
});
