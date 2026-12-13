// @vitest-environment jsdom
/// <reference types="vitest/jsdom" />
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatPage } from '../src/features/Chat';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { LandingChatRoute } from '../src/features/landing/LandingChatRoute';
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
    const plan = within(screen.getByRole('region', { name: 'Trip plan' }));
    expect(plan.getByRole('heading', { name: 'Your trip' })).toBeTruthy();
    expect(plan.getByText('Choose one of the connections it finds')).toBeTruthy();
    expect(screen.getByRole('region', { name: 'Trip route map' })).toBeTruthy();
    expect(
      within(screen.getByRole('region', { name: 'Trip costs' })).getByText(/Expenses appear here/),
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
    expect(screen.getByRole('region', { name: 'Trip plan' })).toBeTruthy();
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
    const steps = within(await screen.findByRole('region', { name: 'Trip plan' }));
    expect(steps.getByRole('heading', { name: /Berlin → Lissabon/ })).toBeTruthy();
    // One day, one numbered section with the legs of the flight.
    expect(steps.getByRole('tab', { name: /Thu 20\..*Travel day.*189,00/ })).toBeTruthy();
    expect(steps.getByRole('heading', { name: 'Day 1' })).toBeTruthy();
    expect(steps.getByText('Flight to Aeroporto de Lisboa')).toBeTruthy();
    const costs = within(screen.getByRole('region', { name: 'Trip costs' }));
    expect(costs.getAllByText(/189,00/).length).toBe(2);
    expect(steps.getByText(/Flight BER → LIS/)).toBeTruthy();
    expect(steps.getByText(/Be at Flughafen Berlin Brandenburg/)).toBeTruthy();
    // What is missing stands above the flight as a hint, not as an entry with a number.
    const hint = within(steps.getByText('The way to the airport is not planned yet').closest('li')!);
    expect(hint.getByText(/Tell the assistant where you start/)).toBeTruthy();
    expect(hint.getByLabelText('Not planned yet')).toBeTruthy();
    const rows = steps.getByRole('list', { name: 'Day 1' }).children;
    expect(rows[0].textContent).toContain('The way to the airport is not planned yet');
    expect(rows[1].textContent).toContain('Flight to Aeroporto de Lisboa');
    // Its button leads to the message input: only the user knows the address.
    await user.click(hint.getByRole('button', { name: 'Enter my address' }));
    expect(document.activeElement).toBe(screen.getByRole('textbox', { name: 'Message' }));
    expect(screen.getByRole('button', { name: 'Chosen' })).toBeTruthy();
    expect(screen.getByRole('region', { name: 'Trip route map' })).toBeTruthy();

    // The dotted paths are explained while they are on the map.
    expect(screen.getByText(/Dotted lines are flights/)).toBeTruthy();
    await send('Florastraße 10');
    await screen.findByText('The way to the airport is planned. Where do you stay?');
    await steps.findByText(/Public transport to Flughafen Berlin Brandenburg/);
    expect(steps.getByText('Home → Flughafen Berlin Brandenburg')).toBeTruthy();
    expect(costs.getByText(/unpriced/)).toBeTruthy();
    expect(steps.queryByText('The way to the airport is not planned yet')).toBeNull();
    // Where the user stays is still open: a hint after the flight, with two ways to answer.
    const stay = within(steps.getByText('Where you stay is still open').closest('li')!);
    expect(stay.getByRole('button', { name: 'Suggest places to stay' })).toBeTruthy();
  });

  it('keeps the previous plan when a new search finds nothing', async () => {
    const { user } = await withQuestion();
    const plan = within(screen.getByRole('region', { name: 'Trip plan' }));
    expect(plan.getByText('Flight to Aeroporto de Lisboa')).toBeTruthy();
    const costs = within(screen.getByRole('region', { name: 'Trip costs' }));
    expect(costs.queryByText(/over Budget/)).toBeNull();

    // A budget far below the flight: the next search finds no connection.
    await user.click(
      screen.getByRole('button', { name: /Budget and trip details/ }),
    );
    const budget = await screen.findByLabelText<HTMLInputElement>(/Budget total/);
    await waitFor(() => expect(budget.value).toBe(''));
    await user.clear(budget);
    await user.type(budget, '100');
    await user.click(screen.getByRole('button', { name: /Update trip/ }));
    await screen.findByText('No flights match this demo search.', undefined, {
      timeout: 3000,
    });

    // The previous result stays on screen, with the failed search explained.
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('No connection within the budget');
    expect(plan.getByText('Flight to Aeroporto de Lisboa')).toBeTruthy();
    expect(costs.getByText(/over Budget/)).toBeTruthy();
    const budgetChip = screen.getByRole('button', {
      name: /Budget and trip details/,
    });
    expect(budgetChip.className).toContain('bg-[#fbdeca]');
    // A whole budget shows no cents.
    expect(budgetChip.textContent).toMatch(/100\s*€\s*budget/);

    // A later search that finds something replaces the old plan and its note.
    await user.click(
      screen.getByRole('button', { name: /Budget and trip details/ }),
    );
    const again = await screen.findByLabelText<HTMLInputElement>(/Budget total/);
    await waitFor(() => expect(again.value).toBe('100'));
    await user.clear(again);
    await user.type(again, '900');
    await user.click(screen.getByRole('button', { name: /Update trip/ }));
    // A new result is found: the note disappears and the old plan is replaced.
    await waitFor(
      () => expect(screen.queryByRole('alert')).toBeNull(),
      { timeout: 3000 },
    );
    expect(
      screen.getByRole('heading', { name: 'Your trip' }),
    ).toBeTruthy();
    expect(budgetChip.className).not.toContain('bg-[#fbdeca]');
  });

  it('offers the ways as a question to click and sends the answer', async () => {
    const { send, user } = await openChat();
    await send('Berlin to Lissabon');
    await screen.findByText(/Did you mean Lissabon/);
    await send('yes');
    await user.click(await screen.findByRole('button', { name: 'Choose this connection' }));
    await screen.findByText('Flight chosen. Where do you start?');
    await send('Florastraße 10');

    // The question is pinned above the input, not a part of the answer; the planned way is selected.
    const pinned = await screen.findByRole('region', { name: 'Open questions' });
    expect(within(screen.getByRole('log')).queryByRole('radio')).toBeNull();
    const question = within(pinned);
    expect(question.getByText('Open question 1 of 1')).toBeTruthy();
    expect(question.getByText('Wie möchtest du zum Flughafen kommen?')).toBeTruthy();
    expect(question.getByRole<HTMLInputElement>('radio', { name: /S9/ }).checked).toBe(true);
    // The answer in the chat says where the question is.
    expect(within(screen.getByRole('log')).getByText(/The question is pinned below/)).toBeTruthy();
    await user.click(question.getByRole('radio', { name: /Taxi/ }));
    await user.click(question.getByRole('button', { name: /Use this way/ }));

    // The click went out as `fields.way_choices`: it is in the chat as a sentence
    // of the user, and the agent says back what is set now.
    await screen.findByText('Changed: access → mode:taxi.');
    expect(within(screen.getByRole('log')).getByText('Zum Flughafen nehme ich ein Taxi.')).toBeTruthy();
    // The question is answered: nothing is pinned any more.
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Open questions' })).toBeNull());
    // It can be asked again, from the answer in the chat or from the way in the plan.
    await user.click(screen.getByRole('button', { name: 'Ask again' }));
    const again = within(screen.getByRole('region', { name: 'Open questions' }));
    expect(again.getByRole<HTMLInputElement>('radio', { name: /Taxi/ }).checked).toBe(true);
    await user.click(again.getByRole('button', { name: /Keep as planned/ }));
    expect(screen.queryByRole('region', { name: 'Open questions' })).toBeNull();
    const plan = within(screen.getByRole('region', { name: 'Trip plan' }));
    await user.click(plan.getByRole('button', { name: 'Other ways' }));
    expect(screen.getByRole('region', { name: 'Open questions' })).toBeTruthy();
  });

  /** A chat with the flight chosen and the start address given: one question is pinned. */
  async function withQuestion() {
    const chat = await openChat();
    await chat.send('Berlin to Lissabon');
    await screen.findByText(/Did you mean Lissabon/);
    await chat.send('yes');
    await chat.user.click(await screen.findByRole('button', { name: 'Choose this connection' }));
    await screen.findByText('Flight chosen. Where do you start?');
    await chat.send('Florastraße 10');
    await screen.findByRole('region', { name: 'Open questions' });
    return chat;
  }

  it('keeps an ignored question pinned while the user writes about something else', async () => {
    const { send, user } = await withQuestion();
    // The user does not answer and writes on: the question stays, as one line.
    await send('Hotel Avenida');
    await screen.findByText('Your accommodation is noted.');
    const pinned = screen.getByRole('region', { name: 'Open questions' });
    expect(within(pinned).getByText('1 open question')).toBeTruthy();
    expect(within(pinned).getByText('Wie möchtest du zum Flughafen kommen?')).toBeTruthy();
    expect(within(pinned).queryByRole('radio')).toBeNull();
    await send('Castelo de São Jorge');
    await screen.findByText(/Noted as an open idea/);
    expect(screen.getByRole('region', { name: 'Open questions' })).toBeTruthy();

    // A click opens it again; it can still be answered.
    await user.click(within(screen.getByRole('region', { name: 'Open questions' })).getByRole('button', { expanded: false }));
    const question = within(screen.getByRole('region', { name: 'Open questions' }));
    expect(question.getAllByRole('radio')).toHaveLength(2);
    await user.click(question.getByRole('button', { name: 'Minimise the question' }));
    expect(within(screen.getByRole('region', { name: 'Open questions' })).queryByRole('radio')).toBeNull();
  });

  it('closes the question with the X and remembers that after a reload', async () => {
    const { user, view } = await withQuestion();
    await user.click(
      within(screen.getByRole('region', { name: 'Open questions' })).getByRole('button', {
        name: 'Close without answering',
      }),
    );
    expect(screen.queryByRole('region', { name: 'Open questions' })).toBeNull();
    // Nothing was sent: the answer before it is still the newest message.
    const messages = within(screen.getByRole('log'));
    expect(messages.queryByText(/Changed:/)).toBeNull();
    expect(messages.getByText(/The plan stays as it is/)).toBeTruthy();

    view.unmount();
    render(<ChatPage />);
    await screen.findByText('The way to the airport is planned. Where do you stay?');
    await screen.findByText('Home → Flughafen Berlin Brandenburg');
    expect(screen.queryByRole('region', { name: 'Open questions' })).toBeNull();
    // The way in the plan still offers its other answers.
    await user.click(screen.getByRole('button', { name: 'Other ways' }));
    expect(screen.getByRole('region', { name: 'Open questions' })).toBeTruthy();
  });

  it('shows an entry without a time as an open idea and plans it by a click on a time', async () => {
    const { send, user } = await withQuestion();
    await send('Hotel Avenida');
    await screen.findByText('Your accommodation is noted.');
    await send('Castelo de São Jorge');
    await screen.findByText(/Noted as an open idea/);

    // The plan shows the day of the idea: nothing on the timeline, the idea below it.
    const plan = within(screen.getByRole('region', { name: 'Trip plan' }));
    await plan.findByRole('heading', { name: 'Day 2' });
    expect(plan.getByText(/No time yet/)).toBeTruthy();
    const ideas = within(plan.getByRole('region', { name: 'Open ideas' }));
    expect(ideas.getByText('Castelo de São Jorge')).toBeTruthy();
    const add = ideas.getByRole<HTMLButtonElement>('button', { name: 'Add to the day' });
    expect(add.disabled).toBe(true);

    await user.type(ideas.getByLabelText('Time for Castelo de São Jorge'), '14:00');
    await user.click(add);
    // The click is in the chat as a sentence of the user, and the agent answers.
    const messages = within(screen.getByRole('log'));
    await messages.findByText('„Castelo de São Jorge“ um 14:00 Uhr.');
    await messages.findByText('The day is planned again.');
    // The entry is on the timeline now; how the day starts and ends is asked, not assumed.
    await plan.findByRole('heading', { name: 'Day 2' });
    expect(plan.queryByRole('region', { name: 'Open ideas' })).toBeNull();
    const rows = [...plan.getByRole('list', { name: 'Day 2' }).children].map((row) => row.textContent);
    expect(rows).toHaveLength(3);
    expect(rows[0]).toContain('How you get to Castelo de São Jorge is open');
    expect(rows[1]).toContain('14:00');
    expect(rows[2]).toContain('What comes after Castelo de São Jorge is open');

    await user.click(plan.getByRole('button', { name: 'From my accommodation' }));
    await messages.findByText('Ich starte an der Unterkunft.');
    await waitFor(() => expect(plan.queryByText(/How you get to/)).toBeNull());
    expect(plan.getByText(/What comes after/)).toBeTruthy();
    await user.click(plan.getByRole('button', { name: 'Back to my accommodation' }));
    await messages.findByText('Danach gehe ich zurück zur Unterkunft.');
    await waitFor(() => expect(plan.queryByText(/What comes after/)).toBeNull());
  });

  it('removes an open idea by a click', async () => {
    const { send, user } = await withQuestion();
    await send('Hotel Avenida');
    await screen.findByText('Your accommodation is noted.');
    await send('Castelo de São Jorge');
    const plan = within(screen.getByRole('region', { name: 'Trip plan' }));
    const ideas = within(await plan.findByRole('region', { name: 'Open ideas' }));
    await user.click(ideas.getByRole('button', { name: 'Remove Castelo de São Jorge' }));
    await within(screen.getByRole('log')).findByText('Streich „Castelo de São Jorge“.');
    await waitFor(() => expect(plan.queryByRole('region', { name: 'Open ideas' })).toBeNull());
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

describe('landing draft handoff', () => {
  it('prefills the existing chat without sending and clears navigation state', async () => {
    server.use(...createMockHandlers({ scenario: 'success' }));
    const router = createMemoryRouter([
      { path: '/chat', element: <LandingChatRoute /> },
    ], { initialEntries: [{ pathname: '/chat', state: { landingDraft: 'I want to travel' } }] });
    render(<RouterProvider router={router} />);
    const user = userEvent.setup();
    const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Message' });
    await waitFor(() => expect(input.disabled).toBe(false));
    expect(input.value).toBe('I want to travel');
    expect(router.state.location.state).toBeNull();
    expect(within(screen.getByRole('log')).queryByText('I want to travel')).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Send' }));
    await within(screen.getByRole('log')).findByText('Still needed: origin.');
    expect(within(screen.getByRole('log')).getAllByText('I want to travel')).toHaveLength(1);
  });
});
