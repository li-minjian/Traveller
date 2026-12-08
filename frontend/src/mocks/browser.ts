import { setupWorker } from 'msw/browser';
import { createAgentHandlers } from './agent';
import { createMockHandlers } from './handlers';
import type { MockScenario } from './handlers';

export async function startMockApi() {
  const requested = new URLSearchParams(location.search).get('scenario');
  const scenario: MockScenario =
    requested === 'empty' || requested === 'backend-error' || requested === 'api-error'
      ? requested
      : 'success';
  // A turn runs a few seconds and shows its steps, as against the real backend.
  const agent = createAgentHandlers({ responseDelay: 300, pollsUntilDone: 6 });
  // The agentic mode's handlers first: the guided ones end with a catch-all 404.
  const worker = setupWorker(...agent.handlers, ...createMockHandlers({
    scenario, storage: sessionStorage, responseDelay: 400,
  }));
  await worker.start({
    serviceWorker: { url: '/mockServiceWorker.js' },
    onUnhandledRequest: 'bypass',
  });
  return scenario;
}
