function isDemoWorker(worker: ServiceWorker | null): boolean {
  if (!worker) return false;
  const script = new URL(worker.scriptURL);
  return script.origin === window.location.origin && script.pathname === '/mockServiceWorker.js';
}

export async function retireDemoWorker(): Promise<void> {
  if (!('serviceWorker' in navigator)) return;
  const serviceWorker = navigator.serviceWorker;
  const controller = serviceWorker.controller;
  // Other Demo tabs can keep an unregistered worker alive. Retire this
  // client from MSW immediately without reloading or touching stored state.
  if (isDemoWorker(controller)) controller?.postMessage('CLIENT_CLOSED');
  const registrations = await serviceWorker.getRegistrations();
  await Promise.all(registrations.filter((registration) =>
    isDemoWorker(registration.active) || isDemoWorker(registration.waiting) || isDemoWorker(registration.installing),
  ).map((registration) => registration.unregister()));
}
