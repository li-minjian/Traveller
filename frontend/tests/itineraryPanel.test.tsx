// @vitest-environment jsdom
/// <reference types="vitest/jsdom" />
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ItineraryPanel } from '../src/features/chat/ItineraryPanel';
import { dayTabLabel } from '../src/features/chat/format';
import type { Itinerary } from '../src/features/chat/itinerary';

afterEach(cleanup);

/** An itinerary with one empty, but tabbable, day per requested day. */
function longTrip(dayCount: number): Itinerary {
  return {
    title: 'Long trip',
    destination: 'Barcelona',
    vibe: 'City & culture',
    costs: { budget: 0, flights: 0, transport: 0, stay: 0 },
    days: Array.from({ length: dayCount }, (_, index) => ({
      dayNumber: index + 1,
      theme: `Theme ${index + 1}`,
      area: null,
      summary: null,
      tagline: `Tagline ${index + 1}`,
      estimatedCost: 100 + index,
      steps: [],
    })),
  };
}

const noop = vi.fn();

function DayTimelineHarness({ itinerary }: { itinerary: Itinerary }) {
  const [selectedDayNumber, setSelectedDayNumber] = useState(
    itinerary.days[0]?.dayNumber ?? 1,
  );

  return (
    <ItineraryPanel
      itinerary={itinerary}
      selectedDayNumber={selectedDayNumber}
      departure={null}
      origin={null}
      destination={null}
      datesLabel={null}
      travellers={null}
      budget={0}
      activeStepId={null}
      selectedStepId={null}
      onDaySelect={setSelectedDayNumber}
      onStepHover={noop}
      onStepClick={noop}
      onOpenDetails={noop}
    />
  );
}

describe('itinerary day timeline', () => {
  it('renders one fixed-size tab per day in a horizontal scroll track', () => {
    render(<DayTimelineHarness itinerary={longTrip(12)} />);

    const tabs = screen.getAllByRole('button', { name: /^Day \d+:/ });
    expect(tabs).toHaveLength(12);
    expect(tabs[0]?.closest('.overflow-x-auto')).toBeTruthy();

    for (const tab of tabs) {
      expect(tab.className).toContain('w-[77px]');
      expect(tab.className).toContain('h-[78px]');
      expect(tab.className).toContain('shrink-0');
    }

    const track = tabs[0]?.parentElement;
    expect(track?.querySelectorAll('svg')).toHaveLength(1);
    expect(track?.querySelector('line')?.getAttribute('marker-end')).toContain(
      'url(',
    );
    expect(track?.querySelector('span[aria-hidden="true"]')).toBeNull();
  });

  it('uses English weekday labels for dated trips', () => {
    expect(dayTabLabel('2026-12-23', 0)).toBe('Wed 23.');
    expect(dayTabLabel('2026-12-23', 1)).toBe('Thu 24.');
  });

  it('switches to a later day of a long trip', async () => {
    const user = userEvent.setup();
    render(<DayTimelineHarness itinerary={longTrip(12)} />);

    await user.click(
      screen.getByRole('button', { name: 'Day 12: Tagline 12' }),
    );
    expect(screen.getByRole('heading', { name: 'Day 12' })).toBeTruthy();
  });
});
