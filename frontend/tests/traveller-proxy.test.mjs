import { getVercelOidcToken } from '@vercel/oidc';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import handler from '../api/traveller.mjs';

vi.mock('@vercel/oidc', () => ({ getVercelOidcToken: vi.fn(async () => 'synthetic-oidc-token') }));

const origin = 'https://traveller-vs.vercel.app';

beforeEach(() => {
  vi.stubEnv('VERCEL_ENV', 'production');
  vi.stubEnv('TRAVELLER_DEPLOYMENT_MODE', '');
  vi.stubEnv('TRAVELLER_BACKEND_URL', 'https://backend.run.app');
  vi.stubEnv('TRAVELLER_BACKEND_AUDIENCE', 'https://backend.run.app');
  vi.stubEnv('TRAVELLER_WIF_AUDIENCE', 'synthetic-audience');
  vi.stubEnv('TRAVELLER_CALLER_SERVICE_ACCOUNT', 'synthetic@example.invalid');
});

afterEach(() => {
  vi.clearAllMocks();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe('hosted Vercel proxy', () => {
  it('fails closed on missing Production configuration and explicit Demo', async () => {
    const hosted = new Request(origin + '/api/v1/health/', { headers: { 'x-traveller-client': 'hosted' } });
    vi.stubEnv('TRAVELLER_WIF_AUDIENCE', undefined);
    expect((await handler.fetch(new Request(origin + '/api/v1/health/'))).status).toBe(404);
    expect((await handler.fetch(hosted)).status).toBe(503);
    vi.stubEnv('TRAVELLER_DEPLOYMENT_MODE', 'demo');
    expect((await handler.fetch(new Request(origin + '/api/v1/health/'))).status).toBe(404);
    expect(getVercelOidcToken).not.toHaveBeenCalled();
  });

  it('rejects unknown paths, methods, origins and oversized bodies before minting credentials', async () => {
    const request = (path, method, headers = {}, body) => new Request(origin + path, {
      method, headers: { 'x-traveller-client': 'hosted', ...headers }, body,
    });
    expect((await handler.fetch(request('/api/v1/admin/', 'GET'))).status).toBe(404);
    expect((await handler.fetch(request('/api/v1/health/', 'POST'))).status).toBe(405);
    expect((await handler.fetch(request('/api/v1/planning-sessions/', 'POST', { origin: 'https://other.invalid' }))).status).toBe(403);
    const headers = { origin, 'content-type': 'application/json' };
    expect((await handler.fetch(request('/api/v1/planning-sessions/', 'POST', headers, 'x'.repeat(25000)))).status).toBe(413);
    expect(getVercelOidcToken).not.toHaveBeenCalled();
  });

  it('forwards only the verified client address and guest cookie in a hosted request', async () => {
    const upstream = vi.fn()
      .mockResolvedValueOnce(Response.json({ access_token: 'synthetic-access' }))
      .mockResolvedValueOnce(Response.json({ token: 'synthetic-id' }))
      .mockResolvedValueOnce(Response.json({ error: {} }, { status: 429, headers: { 'Retry-After': '60' } }));
    vi.stubGlobal('fetch', upstream);
    const result = await handler.fetch(new Request(origin + '/api/v1/planning-sessions/', {
      method: 'POST',
      headers: {
        origin, 'content-type': 'application/json',
        'x-traveller-client': 'hosted',
        'x-vercel-forwarded-for': '192.0.2.1', 'x-traveller-client-ip': '192.0.2.2',
        cookie: 'unrelated=secret; __Host-traveller=guest',
      },
      body: '{"title":"Guest trip"}',
    }));
    const [, options] = upstream.mock.calls[2];
    expect(options.headers.get('x-traveller-client-ip')).toBe('192.0.2.1');
    expect(options.headers.get('cookie')).toBe('__Host-traveller=guest');
    expect(options.headers.get('x-serverless-authorization')).toBe('Bearer synthetic-id');
    expect(result.status).toBe(429);
    expect(result.headers.get('retry-after')).toBe('60');
    expect(result.headers.has('x-serverless-authorization')).toBe(false);
  });
});
