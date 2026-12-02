import { describe, expect, it } from 'vitest';
import type { StoredRoute, TripItinerary } from '../src/api/client';
import { routeFromItinerary, routeFromJourney } from '../src/features/chat/route';
import type { RouteDay } from '../src/features/chat/route';
import {
  plannedItinerary, stayDate, withDayEnds, withEntry, withHome, withIdea, withStay,
} from '../src/mocks/itinerary';
import { journey } from '../src/mocks/journey';

// What is not planned is a hint at its place on the timeline. Nothing is
// assumed in its place: not a way, and not how a day starts and ends.

const [flight] = plannedItinerary.routes;

/** The flight home on 23.05., and the ways around both flights where asked for. */
function way(kind: StoredRoute['kind'], departure: string, arrival: string): StoredRoute {
  return {
    ...flight,
    kind,
    mode: kind === 'return' ? 'flight' : 'transit',
    departure,
    arrival,
    legs: flight.legs.map((leg) => ({
      ...leg,
      mode: kind === 'return' ? ('flight' as const) : ('transit' as const),
      departure,
      arrival,
    })),
  };
}
const flightHome = way('return', '2027-05-23T18:00:00+01:00', '2027-05-23T22:45:00+02:00');

function day(itinerary: TripItinerary, date: string): RouteDay {
  const found = routeFromItinerary(itinerary)!.days.find((candidate) => candidate.date === date);
  if (!found) throw new Error(`no day ${date}`);
  return found;
}

/** The rows of a day as the plan shows them: hints above the section they belong to. */
function rows(found: RouteDay): string[] {
  const placed = new Set(found.sections.map((section) => section.id));
  return [
    ...found.sections.flatMap((section) => [
      ...found.hints.filter((hint) => hint.before === section.id).map((hint) => hint.id),
      section.id,
    ]),
    ...found.hints
      .filter((hint) => hint.before === null || !placed.has(hint.before))
      .map((hint) => hint.id),
  ];
}

describe('hints for the ways to and from the airports', () => {
  it('puts the missing way to the airport above the flight, the missing stay after it', () => {
    const outbound = day(plannedItinerary, '2027-05-20');
    expect(rows(outbound)).toEqual(['hint-access', 'out', 'hint-egress']);
    const [access, egress] = outbound.hints;
    expect(access.title).toBe('The way to the airport is not planned yet');
    expect(access.text).toMatch(/where you start/);
    expect(access.actions).toEqual([{ kind: 'write', label: 'Enter my address' }]);
    expect(egress.title).toBe('Where you stay is still open');
    expect(egress.actions.map((action) => action.kind)).toEqual(['write', 'say']);
    // The same is still said in words, for whoever reads the notes.
    expect(routeFromItinerary(plannedItinerary)!.notes[0]).toMatch(/tell the assistant where you start/);
  });

  it('says that a way could not be planned when the address is known', () => {
    const itinerary = withStay(
      // The address is known, but no way was found from it.
      { ...withHome(plannedItinerary, 'Florastraße 10'), routes: [flight] },
      'Rua Augusta 10',
    );
    const outbound = day(itinerary, '2027-05-20');
    // The accommodation is an entry of the day: the hint stands between the flight and it.
    expect(rows(outbound)).toEqual(['hint-access', 'out', 'hint-egress', 'stay']);
    expect(outbound.hints.map((hint) => [hint.title, hint.actions])).toEqual([
      ['The way to the airport is not planned yet', []],
      ['The way to your accommodation is not planned yet', []],
    ]);
    expect(outbound.hints[0].text).toMatch(/could not be planned/);
  });

  it('has no hint for a way that is planned', () => {
    const outbound = day(withHome(plannedItinerary, 'Florastraße 10'), '2027-05-20');
    expect(rows(outbound)).toEqual(['access', 'out', 'hint-egress']);
  });

  it('shows what is missing on the day of the flight home, and nothing if all is planned', () => {
    const round = { ...plannedItinerary, routes: [flight, flightHome] };
    const last = day(round, '2027-05-23');
    expect(last.label).toBe('Return');
    expect(rows(last)).toEqual(['hint-return-access', 'back', 'hint-return-egress']);
    expect(last.hints[0].text).toMatch(/knows where you stay/);
    expect(last.hints[1].text).toMatch(/knows where you start/);

    const complete = {
      ...round,
      routes: [
        way('access', '2027-05-20T04:00:00+02:00', '2027-05-20T04:40:00+02:00'),
        flight,
        way('egress', '2027-05-20T10:00:00+01:00', '2027-05-20T10:40:00+01:00'),
        way('return_access', '2027-05-23T15:00:00+01:00', '2027-05-23T15:40:00+01:00'),
        flightHome,
        way('return_egress', '2027-05-23T23:00:00+02:00', '2027-05-23T23:40:00+02:00'),
      ],
    };
    const route = routeFromItinerary(complete)!;
    expect(route.days.flatMap((found) => found.hints.map((hint) => hint.id))).toEqual([
      // Only the two days in between: nothing is planned on them.
      'hint-empty-2027-05-21',
      'hint-empty-2027-05-22',
    ]);
    expect(rows(route.days[3])).toEqual(['return_access', 'back', 'return_egress']);
  });

  it('keeps what belongs under the plan as a footnote, not as a hint', () => {
    const route = routeFromItinerary(withHome(plannedItinerary, 'Florastraße 10'))!;
    expect(route.footnotes).toEqual(['The price does not include tickets for local transport.']);
    expect(route.days[0].hints.some((hint) => hint.title.includes('price'))).toBe(false);
  });

  it('marks a search result nobody chose as a preview', () => {
    // The search result carries its airports with coordinates, as the planner sends them.
    const stop = (name: string, code: string, latitude: number, longitude: number) =>
      ({ name, code, coordinates: { latitude, longitude } });
    const route = routeFromJourney({
      ...journey,
      legs: journey.legs.map((leg) => ({
        ...leg,
        origin_stop: stop('Flughafen Berlin Brandenburg', 'BER', 52.3667, 13.5033),
        destination_stop: stop('Aeroporto de Lisboa', 'LIS', 38.7742, -9.1342),
      })),
    })!;
    expect(route.days[0].hints.map((hint) => [hint.id, hint.before])).toEqual([['hint-preview', null]]);
    expect(route.footnotes).toEqual([]);
  });
});

describe('hints for the days of the stay', () => {
  const round = withStay({ ...plannedItinerary, routes: [flight, flightHome] }, 'Rua Augusta 10');

  it('offers sights and restaurants on a day without plans', () => {
    const empty = day(round, '2027-05-22');
    expect(empty.label).toBe('Free');
    expect(empty.hints).toHaveLength(1);
    expect(empty.hints[0].title).toBe('Nothing planned for this day yet');
    expect(empty.hints[0].actions).toEqual([
      { kind: 'say', label: 'Suggest sights', text: 'Welche Sehenswürdigkeiten gibt es?' },
      { kind: 'say', label: 'Suggest restaurants', text: 'Welche Restaurants gibt es?' },
    ]);
  });

  it('keeps an entry without a time out of the timeline', () => {
    const ideas = day(withIdea(round, 'Castelo de São Jorge'), stayDate);
    expect(ideas.label).toBe('Ideas');
    expect(ideas.sections).toEqual([]);
    expect(ideas.ideas.map((section) => section.title)).toEqual(['Castelo de São Jorge']);
    // The timeline says why it is empty; it offers no lists, the idea is the next step.
    expect(ideas.hints.map((hint) => [hint.id, hint.actions])).toEqual([
      [`hint-untimed-${stayDate}`, []],
    ]);
  });

  it('asks how a day with an entry starts and ends instead of assuming it', () => {
    const timed = withEntry(withIdea(round, 'Castelo de São Jorge'), {
      date: stayDate, title: 'Castelo de São Jorge', start: '14:00',
    });
    const open = day(timed, stayDate);
    expect(open.label).toBe('Plans');
    expect(open.ideas).toEqual([]);
    expect(rows(open)).toEqual([`hint-start-${stayDate}`, 'item-0', `hint-end-${stayDate}`]);
    const [start, end] = open.hints;
    expect(start.title).toBe('How you get to Castelo de São Jorge is open');
    expect(start.actions[0]).toEqual({
      kind: 'day_end', label: 'From my accommodation', date: stayDate, end: 'start',
    });
    expect(end.title).toBe('What comes after Castelo de São Jorge is open');
    expect(end.actions).toEqual([
      { kind: 'day_end', label: 'Back to my accommodation', date: stayDate, end: 'end' },
      { kind: 'say', label: 'Restaurants nearby', text: 'Welche Restaurants gibt es in der Nähe von Castelo de São Jorge?' },
    ]);

    // Each answer takes its hint away.
    const started = withDayEnds(timed, { date: stayDate, start: 'stay' });
    expect(rows(day(started, stayDate))).toEqual(['item-0', `hint-end-${stayDate}`]);
    const both = withDayEnds(started, { date: stayDate, end: 'stay' });
    expect(day(both, stayDate).hints).toEqual([]);
  });

  it('puts the hints around the first and the last entry of several', () => {
    let itinerary = withIdea(withIdea(round, 'Castelo de São Jorge'), 'Sé de Lisboa');
    itinerary = withEntry(itinerary, { date: stayDate, title: 'Sé de Lisboa', start: '10:00' });
    itinerary = withEntry(itinerary, { date: stayDate, title: 'Castelo de São Jorge', start: '14:00' });
    const found = day(itinerary, stayDate);
    // item-1 is the cathedral in the morning, item-0 the castle in the afternoon.
    expect(rows(found)).toEqual([`hint-start-${stayDate}`, 'item-1', 'item-0', `hint-end-${stayDate}`]);
    expect(found.hints[0].title).toContain('Sé de Lisboa');
    expect(found.hints[1].title).toContain('Castelo de São Jorge');
  });

  it('asks nothing about the accommodation while there is none, or the backend does not say', () => {
    const timed = (itinerary: TripItinerary) =>
      withEntry(withIdea(itinerary, 'Castelo de São Jorge'), {
        date: stayDate, title: 'Castelo de São Jorge', start: '14:00',
      });
    const without = timed({ ...plannedItinerary, routes: [flight, flightHome] });
    expect(day(without, stayDate).hints).toEqual([]);
    // An older backend sends no `day_ends`: nothing is claimed to be open then.
    const older = { ...timed(round), day_ends: undefined };
    expect(day(older, stayDate).hints).toEqual([]);
  });
});
