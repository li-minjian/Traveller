// @vitest-environment jsdom
/// <reference types="vitest/jsdom" />
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { agentConversationKey, agentPolling } from '../src/features/agent/AgentChat';
import { ChatPage } from '../src/features/ChatPage';
import { createAgentHandlers } from '../src/mocks/agent';
import type { AgentScenario } from '../src/mocks/agent';
import { createMockHandlers } from '../src/mocks/handlers';

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  vi.stubGlobal('localStorage', jsdom.window.localStorage);
  agentPolling.intervalMs = 5;
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  server.resetHandlers();
  agentPolling.intervalMs = 1000;
});
afterAll(() => server.close());

async function openPage(agentScenario: AgentScenario = 'questions-then-proposal', pollsUntilDone = 1) {
  const agent = createAgentHandlers({ scenario: agentScenario, pollsUntilDone });
  // Before the guided mocks: they end with a catch-all 404.
  server.use(...agent.handlers, ...createMockHandlers());
  render(<ChatPage />);
  const user = userEvent.setup();
  const guidedInput = screen.getByRole<HTMLInputElement>('textbox', { name: 'Message' });
  await waitFor(() => expect(guidedInput.disabled).toBe(false));
  const switchTo = async (label: 'Geführt' | 'Agentisch') => {
    // The switch is in the header of whichever mode is visible.
    const visible = screen.getAllByRole('radio', { name: label }).find((radio) => radio.closest('[hidden]') === null);
    await user.click(visible!);
  };
  return { user, guidedInput, switchTo, sent: agent.sent };
}

function agentInput() {
  return screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'Nachricht an den Agenten' });
}

async function sendToAgent(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.type(agentInput(), text);
  await user.click(screen.getByRole('button', { name: 'Senden' }));
}

describe('mode switch', () => {
  it('opens in the guided mode and mounts the agentic mode only when chosen', async () => {
    const { switchTo } = await openPage();
    expect(screen.getByRole('radio', { name: 'Geführt' }).getAttribute('aria-checked')).toBe('true');
    expect(screen.queryByRole('log', { name: 'Agentischer Verlauf' })).toBeNull();

    await switchTo('Agentisch');
    expect(screen.getByRole('log', { name: 'Agentischer Verlauf' })).toBeTruthy();
    const guided = document.querySelector('[data-chat-mode="guided"]');
    expect(guided?.hasAttribute('hidden')).toBe(true);
  });

  it('keeps the state of both modes when switching back and forth', async () => {
    const { user, guidedInput, switchTo } = await openPage();
    await user.type(guidedInput, 'Halbfertige Nachricht');

    await switchTo('Agentisch');
    await sendToAgent(user, 'Ich will nach Lissabon');
    await screen.findByText(/Von welcher Stadt aus startest du\?/);
    await user.type(agentInput(), 'Ab Berlin');

    await switchTo('Geführt');
    expect(guidedInput.value).toBe('Halbfertige Nachricht');
    await switchTo('Agentisch');
    expect(agentInput().value).toBe('Ab Berlin');
    expect(screen.getByText('Ich will nach Lissabon')).toBeTruthy();
  });
});

describe('agentic mode', () => {
  it('asks for what is missing, continues in the same conversation and shows the proposal', async () => {
    const { user, switchTo, sent } = await openPage();
    await switchTo('Agentisch');
    await sendToAgent(user, 'Ich will nach Lissabon');
    await screen.findByText(/Du kannst alles in einer Nachricht beantworten/);

    await sendToAgent(user, 'Ab Berlin, zu zweit');
    const proposal = await screen.findByRole('article', { name: /Vorschlag: Berlin → Lissabon/ });
    expect(sent.map((item) => item.id)).toEqual([sent[0].id, sent[0].id]);
    expect(localStorage.getItem(agentConversationKey)).toBe(sent[0].id);

    const view = within(proposal);
    expect(view.getByTestId('booking-note').textContent).toContain('nichts gebucht');
    expect(view.getByRole('list', { name: 'Ablauf' }).children).toHaveLength(4);
    expect(view.getByText('17.12. 07:05–10:45')).toBeTruthy();
    expect(view.getByText('238,00 €')).toBeTruthy();
    // Estimates, demo data and outages are named, not hidden.
    expect(within(view.getByRole('region', { name: 'Demo-Daten' })).getByText('Unterkunft')).toBeTruthy();
    expect(within(view.getByRole('region', { name: 'Geschätzt' })).getByText('Weg vom Flughafen zur Unterkunft'))
      .toBeTruthy();
    expect(view.getByRole('region', { name: 'Nicht erreichbar' }).textContent).toContain('Fahrplan');
    expect(view.getByTestId('budget').textContent).toContain('noch nicht sicher');
    expect(view.getByTestId('run-summary').textContent).toContain('2 Spezialagenten');
    expect(view.getByTestId('run-summary').textContent).toContain('43.123 Tokens (41.250 ein, 1.873 aus)');
  });

  it('shows the steps of the running turn', async () => {
    // The turn never finishes here: the page keeps asking and shows every step.
    const { user, switchTo } = await openPage('proposal', 1000);
    await switchTo('Agentisch');
    await sendToAgent(user, 'Berlin nach Lissabon');
    const steps = await screen.findByRole('list', { name: 'Schritte des Agenten' });
    expect(await within(steps).findByText('Routenrechner: Reise von Tür zu Tür')).toBeTruthy();
    expect(within(steps).getByText('Flüge suchen: Berlin → Lissabon')).toBeTruthy();
    expect(screen.getByRole('status').textContent).toContain('Der Agent plant');
    expect(agentInput().disabled).toBe(true);
  });

  it('follows a turn that is still running after a reload', async () => {
    agentPolling.intervalMs = 60_000;
    const { user, switchTo } = await openPage('proposal');
    await switchTo('Agentisch');
    await sendToAgent(user, 'Berlin nach Lissabon');
    await screen.findByRole('list', { name: 'Schritte des Agenten' });
    cleanup();

    agentPolling.intervalMs = 5;
    render(<ChatPage />);
    await userEvent.setup().click(screen.getByRole('radio', { name: 'Agentisch' }));
    expect(await screen.findByRole('article', { name: /Vorschlag/ })).toBeTruthy();
    expect(screen.getByText('Berlin nach Lissabon')).toBeTruthy();
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('reloads the conversation of this browser', async () => {
    const { user, switchTo } = await openPage('proposal');
    await switchTo('Agentisch');
    await sendToAgent(user, 'Berlin nach Lissabon');
    await screen.findByRole('article');
    cleanup();

    render(<ChatPage />);
    await userEvent.setup().click(screen.getByRole('radio', { name: 'Agentisch' }));
    expect(await screen.findByText('Berlin nach Lissabon')).toBeTruthy();
    expect(await screen.findByRole('article', { name: /Vorschlag/ })).toBeTruthy();
  });
});

describe('agent failures stay in the agentic mode', () => {
  it('shows an unavailable agent and leaves the guided chat working', async () => {
    const { user, guidedInput, switchTo } = await openPage('unavailable');
    await switchTo('Agentisch');
    await sendToAgent(user, 'Nach Lissabon');
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('Der geführte Modus ist davon nicht betroffen.');

    await switchTo('Geführt');
    await user.type(guidedInput, 'I want to travel');
    await user.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText('Still needed: origin.')).toBeTruthy();
  });

  it('says why a turn failed and keeps the message for sending it again', async () => {
    const { user, switchTo } = await openPage('failing');
    await switchTo('Agentisch');
    await sendToAgent(user, 'Nach Lissabon');
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('Rate-Limit');
    expect(alert.textContent).toContain('Der geführte Modus ist davon nicht betroffen.');
    expect(agentInput().value).toBe('Nach Lissabon');
    expect(agentInput().disabled).toBe(false);
    expect(screen.queryByText('Nach Lissabon', { selector: 'p' })).toBeNull();
  });

  it('catches a crash of the agentic view without touching the guided chat', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const { user, guidedInput, switchTo } = await openPage('broken');
    await user.type(guidedInput, 'kept');
    await switchTo('Agentisch');
    await sendToAgent(user, 'Nach Lissabon');
    expect((await screen.findByRole('alert')).textContent).toContain('Der agentische Modus ist ausgefallen');

    await switchTo('Geführt');
    expect(guidedInput.value).toBe('kept');
    expect(guidedInput.disabled).toBe(false);
  });
});
