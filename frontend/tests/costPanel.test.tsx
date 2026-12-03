// @vitest-environment jsdom
/// <reference types="vitest/jsdom" />
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import type { Money } from '../src/api/client';
import { CostPanel } from '../src/features/chat/CostPanel';
import type { TripCosts } from '../src/features/chat/route';

afterEach(cleanup);

const costs = (overrides: Partial<TripCosts> = {}): TripCosts => ({
  currency: 'EUR',
  travelers: 1,
  flights: 238,
  ways: 17.5,
  // The route builds the total from the priced parts.
  total: 255.5,
  estimated: false,
  unpricedWays: false,
  ...overrides,
});

const budget = (
  amount: number,
  basis: Money['basis'] = 'trip_total',
): Money => ({ amount, currency: 'EUR', basis });

const overflow = () => screen.queryByTestId('budget-overflow');

describe('Trip costs', () => {
  it('shows the free part of the budget without any overflow hatching', () => {
    render(<CostPanel costs={costs()} budget={budget(900)} />);
    expect(screen.getByText(/28% des Budgets verplant/)).toBeTruthy();
    expect(screen.getByText(/644,50/)).toBeTruthy();
    expect(screen.getByText(/frei/)).toBeTruthy();
    expect(overflow()).toBeNull();
    expect(
      screen.getByRole('button', { name: /Gesamt/ }).className,
    ).toContain('bg-teal');
  });

  it('marks the part beyond the budget with a striped section', () => {
    render(<CostPanel costs={costs()} budget={budget(200)} />);
    const status = screen.getByText(/128% des Budgets verplant/);
    expect(status.textContent).toContain('55,50');
    expect(status.textContent).toContain('über Budget');

    const stripe = overflow();
    expect(stripe).toBeTruthy();
    // The limit falls at 200 of 255.50: the left edge of the striped section.
    expect(parseFloat(stripe!.style.left)).toBeCloseTo((200 / 255.5) * 100);
    // Greyed out behind the stripes, which run at the Penpot angle.
    expect(stripe!.style.backgroundColor).toContain('237, 239, 239');
    expect(stripe!.style.backgroundColor).toContain('0.45');
    expect(stripe!.style.backgroundImage).toContain('70deg');
    expect(stripe!.style.backgroundImage).toContain('repeating-linear-gradient');
    // The striped section ends in the bar's rounded cap, so its tip sits where
    // the straight edge would have been.
    expect(stripe!.className).toContain('right-0');
    expect(stripe!.className).toContain('rounded-r-full');
    // The continue button turns red with the rest of the error state.
    expect(
      screen.getByRole('button', { name: /Gesamt/ }).className,
    ).toContain('bg-[#7e0820]');
    // A whole budget shows no cents.
    expect(screen.getByText(/Budget 200/)).toBeTruthy();
    expect(screen.queryByText(/Budget 200,00/)).toBeNull();
  });

  it('keeps the cents of a budget that has them', () => {
    render(<CostPanel costs={costs()} budget={budget(200.5)} />);
    expect(screen.getByText(/Budget 200,50/)).toBeTruthy();
  });

  it('scales the bar to the total once the budget is exceeded', () => {
    render(<CostPanel costs={costs()} budget={budget(200)} />);
    const bar = screen.getByRole('img', { name: /Budget überschritten/ });
    const widths = [...bar.children]
      .filter(
        (child): child is HTMLElement =>
          child instanceof HTMLElement && child.dataset.testid !== 'budget-overflow',
      )
      .map((span) => parseFloat(span.style.width));
    // Flights and ways fill the bar by their share of the total (255.50).
    expect(widths[0]).toBeCloseTo((238 / 255.5) * 100);
    expect(widths[1]).toBeCloseTo((17.5 / 255.5) * 100);
    expect(overflow()).toBeTruthy();
  });

  it('counts a per-person budget once per traveller', () => {
    render(
      <CostPanel
        costs={costs({ travelers: 3 })}
        budget={budget(100, 'per_person')}
      />,
    );
    expect(screen.getByText(/85% des Budgets verplant/)).toBeTruthy();
    expect(screen.getByText(/44,50/)).toBeTruthy();
    expect(overflow()).toBeNull();
  });

  it('does not compare a budget in another currency', () => {
    render(
      <CostPanel
        costs={costs()}
        budget={{ amount: 100, currency: 'USD', basis: 'trip_total' }}
      />,
    );
    expect(screen.getByText('Kein Budget angegeben')).toBeTruthy();
    expect(overflow()).toBeNull();
  });
});
