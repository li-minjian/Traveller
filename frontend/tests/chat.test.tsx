// @vitest-environment jsdom
/// <reference types="vitest/jsdom" />
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatPage } from '../src/features/Chat';
import { createMockHandlers } from '../src/mocks/handlers';
import type { MockScenario } from '../src/mocks/handlers';

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  // Use browser storage when the Node version already defines localStorage.
  vi.stubGlobal('localStorage', jsdom.window.localStorage);
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  server.resetHandlers();
});
afterAll(() => server.close());

async function openChat(scenario: MockScenario = 'success', responseDelay = 0) {
  server.use(...createMockHandlers({ scenario, responseDelay }));
  const view = render(<ChatPage />);
  const user = userEvent.setup();
  const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Message' });
  await waitFor(() => expect(input.disabled).toBe(false));

  return {
    view,
    user,
    input,
    async send(text: string) {
      await user.type(input, text);
      await user.click(screen.getByRole('button', { name: 'Send' }));
    },
  };
}

describe('planning chat', () => {
  it('submits text, shows the pending state and asks for missing details', async () => {
    const { send, input } = await openChat('success', 300);
    const messages = within(screen.getByRole('log'));

    await send('I want to travel');
    expect(messages.getByText('I want to travel')).toBeTruthy();
    expect(messages.getByText('thinking…')).toBeTruthy();
    expect(input.disabled).toBe(true);
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Sending…' }).disabled).toBe(true);

    await messages.findByText('Still needed: origin.');
    expect(messages.queryByText('thinking…')).toBeNull();
    expect(input.value).toBe('');
  });

  it('starts with a clean chat and an empty plan', async () => {
    await openChat();
    const messages = within(screen.getByRole('log'));
    expect(messages.getByText(/Tell me where you want to travel from/)).toBeTruthy();
    // No demo trip and no buttons with prepared answers.
    expect(screen.queryByText(/barcelona/i)).toBeNull();
    expect(screen.queryByLabelText('Suggested replies')).toBeNull();
    const plan = within(screen.getByRole('region', { name: 'Trip steps' }));
    expect(plan.getByRole('heading', { name: 'Your trip' })).toBeTruthy();
    expect(plan.getByText('Choose one of the flights it finds')).toBeTruthy();
    expect(screen.getByRole('region', { name: 'Trip route map' })).toBeTruthy();
    expect(
      within(screen.getByRole('region', { name: 'Trip costs' })).getByText(/Costs appear here/),
    ).toBeTruthy();
  });

  it('restores the saved conversation next to the plan', async () => {
    const { send, view } = await openChat();
    await send('I want to travel');
    await screen.findByText('Still needed: origin.');

    view.unmount();
    render(<ChatPage />);
    await screen.findByText('Still needed: origin.');
    const messages = within(screen.getByRole('log'));
    expect(messages.getByText('I want to travel')).toBeTruthy();
    expect(messages.getByText('Still needed: origin.')).toBeTruthy();
    expect(screen.getByRole('region', { name: 'Trip steps' })).toBeTruthy();
    expect(screen.getByRole('region', { name: 'Trip route map' })).toBeTruthy();
  });

  it('updates travelers through the API', async () => {
    const { user } = await openChat();
    await user.click(
      screen.getByRole('button', { name: /Dates & travelers/ }),
    );
    expect(screen.getByLabelText('Departure')).toBeTruthy();
    expect(screen.getByLabelText('Return')).toBeTruthy();
    const travelers = screen.getByLabelText<HTMLInputElement>('Travelers');

    await user.clear(travelers);
    await user.type(travelers, '2');
    await user.click(screen.getByRole('button', { name: /Update trip/ }));
    await screen.findByText('Still needed: origin.');

    // The form closed after the API accepted the structured fields. Reopening
    // shows the trip state returned by the backend.
    await user.click(
      screen.getByRole('button', { name: /Dates & travelers/ }),
    );
    expect(screen.getByLabelText<HTMLInputElement>('Travelers').value).toBe('2');
  });

  it('labels the simulated flight after the inferred destination is confirmed', async () => {
    const { send } = await openChat();
    await send('Berlin to Lissabon');
    await screen.findByText(/Did you mean Lissabon/);
    expect(screen.queryByText(/EX 1201/)).toBeNull();

    await send('yes');
    await screen.findByText('I found a sample flight.');
    expect(screen.getByText(/EX 1201/)).toBeTruthy();
    expect(screen.getByText('Simulated flight')).toBeTruthy();
    expect(screen.getByText('recommended')).toBeTruthy();
  });

  it('stores the chosen connection and shows the trip step by step', async () => {
    const { send, user } = await openChat();
    await send('Berlin to Lissabon');
    await screen.findByText(/Did you mean Lissabon/);
    await send('yes');
    await screen.findByText('I found a sample flight.');
    // Nothing is chosen yet: the plan is still empty.
    expect(screen.getByRole('heading', { name: 'Your trip' })).toBeTruthy();

    await user.click(screen.getByRole('button', { name: 'Choose this connection' }));
    await screen.findByText('Flight chosen. Where do you start?');
    const steps = within(await screen.findByRole('region', { name: 'Trip steps' }));
    expect(steps.getByRole('heading', { name: /Berlin → Lissabon/ })).toBeTruthy();
    // One day, one numbered section with the legs of the flight.
    expect(steps.getByRole('tab', { name: /Thu 20\..*Travel day.*189,00/ })).toBeTruthy();
    expect(steps.getByRole('heading', { name: 'Day 1 · Thursday, 20.05. · Travel day' })).toBeTruthy();
    expect(steps.getByText('Flight to Aeroporto de Lisboa')).toBeTruthy();
    const costs = within(screen.getByRole('region', { name: 'Trip costs' }));
    expect(costs.getAllByText(/189,00/).length).toBe(2);
    expect(steps.getByText('Flight BER → LIS')).toBeTruthy();
    expect(steps.getByText('Be at Flughafen Berlin Brandenburg')).toBeTruthy();
    expect(steps.getByText(/tell the assistant where you start/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Chosen' })).toBeTruthy();
    expect(screen.getByRole('region', { name: 'Trip route map' })).toBeTruthy();

    await send('Florastraße 10');
    await screen.findByText('The way to the airport is planned. Where do you stay?');
    await steps.findByText('Public transport to Flughafen Berlin Brandenburg');
    expect(steps.getByText('Home → Flughafen Berlin Brandenburg')).toBeTruthy();
    expect(costs.getByText('no fares yet')).toBeTruthy();
    expect(steps.getByText('from Florastraße 10')).toBeTruthy();
    expect(steps.queryByText(/tell the assistant where you start/)).toBeNull();
  });

  it('offers the ways as a question to click and sends the answer', async () => {
    const { send, user } = await openChat();
    await send('Berlin to Lissabon');
    await screen.findByText(/Did you mean Lissabon/);
    await send('yes');
    await user.click(await screen.findByRole('button', { name: 'Choose this connection' }));
    await screen.findByText('Flight chosen. Where do you start?');
    await send('Florastraße 10');

    // The newest answer carries the question window, the planned way selected.
    const question = within(await screen.findByRole('region', { name: 'Choose your ways' }));
    expect(question.getByText('Wie möchtest du zum Flughafen kommen?')).toBeTruthy();
    expect(question.getByRole<HTMLInputElement>('radio', { name: /S9/ }).checked).toBe(true);
    await user.click(question.getByRole('radio', { name: /Taxi/ }));
    await user.click(question.getByRole('button', { name: /Confirm/ }));

    // The click went out as `fields.way_choices`; the agent says back what is set now.
    await screen.findByText('Changed: access → mode:taxi.');
    // Only the newest answer can be answered by a click.
    expect(screen.queryByRole('region', { name: 'Choose your ways' })).toBeNull();
  });

  it('shows a no-results reply without a flight card', async () => {
    const { send } = await openChat('empty');
    await send('Berlin to Lissabon');
    await screen.findByText(/Did you mean Lissabon/);
    await send('yes');

    await screen.findByText('No flights match this demo search.');
    expect(screen.queryByText('Simulated flight')).toBeNull();
    expect(screen.queryByText(/EX 1201/)).toBeNull();
  });

  it.each([
    ['backend-error', 'The language model or planner is temporarily unavailable.'],
    ['api-error', 'The input is invalid.'],
  ] as const)('shows the %s message and restores the input for retry', async (scenario, expected) => {
    const { send, input } = await openChat(scenario);
    await send('Plan a trip');
    expect((await screen.findByRole('alert')).textContent).toContain(expected);
    expect(input.value).toBe('Plan a trip');
    expect(input.disabled).toBe(false);
  });
});
