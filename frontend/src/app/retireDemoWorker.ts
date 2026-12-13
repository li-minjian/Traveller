const reloadKey = 'traveller-demo-worker-retirement';

function isDemoWorker(worker: ServiceWorker | null): boolean {
  if (!worker) return false;
  const script = new URL(worker.scriptURL);
  return script.origin === window.location.origin && script.pathname === '/mockServiceWorker.js';
}

export async function retireDemoWorker(): Promise<boolean> {
  if (!('serviceWorker' in navigator)) return true;
  const serviceWorker = navigator.serviceWorker;
  const registrations = await serviceWorker.getRegistrations();
  await Promise.all(registrations.filter((registration) =>
    isDemoWorker(registration.active) || isDemoWorker(registration.waiting) || isDemoWorker(registration.installing),
  ).map((registration) => registration.unregister()));
  if (!isDemoWorker(serviceWorker.controller)) {
    sessionStorage.removeItem(reloadKey);
    return true;
  }
  if (sessionStorage.getItem(reloadKey)) {
    throw new Error('The previous Demo worker still controls this tab.');
  }
  sessionStorage.setItem(reloadKey, 'true');
  window.location.reload();
  return false;
}
