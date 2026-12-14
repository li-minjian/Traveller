import { getVercelOidcToken } from '@vercel/oidc';

const settings = process.env;
const subjectTokenType = 'urn:ietf:params:oauth:token-type:jwt';
const cookieName = '__Host-traveller=';
const sessionId = '[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}';
const sessionPath = new RegExp(`^planning-sessions/${sessionId}(?:/(messages|trip-state|itinerary))?$`);
const referencePath = /^reference-cases(?:\/[a-z0-9_-]+)?$/;
const maxBodyBytes = 24 * 1024;

function error(status, code, message) {
  return Response.json({ error: { code, message } }, {
    status,
    headers: { 'cache-control': 'no-store' },
  });
}

async function googleToken(subject) {
  const exchange = await fetch('https://sts.googleapis.com/v1/token', {
    method: 'POST',
    body: new URLSearchParams({
      grant_type: 'urn:ietf:params:oauth:grant-type:token-exchange',
      requested_token_type: 'urn:ietf:params:oauth:token-type:access_token',
      scope: 'https://www.googleapis.com/auth/cloud-platform',
      audience: settings.TRAVELLER_WIF_AUDIENCE,
      subject_token_type: subjectTokenType,
      subject_token: subject,
    }),
    signal: AbortSignal.timeout(8000),
  });
  if (!exchange.ok) {
    console.error('Traveller STS request failed', exchange.status);
    throw new Error('Token exchange failed');
  }

  const { access_token: accessToken } = await exchange.json();
  const account = encodeURIComponent(settings.TRAVELLER_CALLER_SERVICE_ACCOUNT);
  const identity = await fetch(
    `https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/${account}:generateIdToken`,
    {
      method: 'POST',
      headers: {
        authorization: `Bearer ${accessToken}`,
        'content-type': 'application/json',
      },
      body: JSON.stringify({ audience: settings.TRAVELLER_BACKEND_AUDIENCE, includeEmail: true }),
      signal: AbortSignal.timeout(8000),
    },
  );
  if (!identity.ok) {
    console.error('Traveller identity token request failed', identity.status);
    throw new Error('Cloud Run identity token request failed');
  }
  const { token } = await identity.json();
  return token;
}

export default {
  async fetch(request) {
    if (settings.TRAVELLER_DEPLOYMENT_MODE === 'demo' || !['preview', 'production'].includes(settings.VERCEL_ENV)) {
      return error(404, 'not_found', 'This deployment does not use the hosted API.');
    }
    // Older Demo bundles remain open across a deployment. They never send
    // this marker, so a stopped Demo worker cannot expose the real API.
    if (settings.VERCEL_ENV === 'production' && request.headers.get('x-traveller-client') !== 'hosted') {
      return error(404, 'not_found', 'Reload Traveller to use the hosted API.');
    }
    if (!settings.TRAVELLER_BACKEND_URL || !settings.TRAVELLER_WIF_AUDIENCE ||
        !settings.TRAVELLER_CALLER_SERVICE_ACCOUNT || !settings.TRAVELLER_BACKEND_AUDIENCE) {
      return error(503, 'unavailable', 'The hosted API is not configured.');
    }
    const url = new URL(request.url);
    const route = url.pathname.startsWith('/api/v1/')
      ? url.pathname.slice('/api/v1/'.length)
      : url.searchParams.get('route');
    const path = route?.replace(/\/$/, '');
    const session = sessionPath.exec(path ?? '');
    const canRead = Boolean(session || referencePath.test(path ?? '') || path === 'places' || path === 'health');
    const canWrite = path === 'planning-sessions' || session?.[1] === 'messages';
    if (!canRead && !canWrite) {
      return error(404, 'not_found', 'API route not found.');
    }
    const isPost = request.method === 'POST';
    if (!(isPost && canWrite) && !(request.method === 'GET' && canRead)) {
      return error(405, 'method_not_allowed', 'Method not allowed.');
    }
    if (isPost && request.headers.get('origin') !== url.origin) {
      return error(403, 'forbidden', 'The request must originate from this site.');
    }

    try {
      let body;
      if (isPost) {
        if (request.headers.get('content-type')?.split(';')[0].trim().toLowerCase() !== 'application/json') {
          return error(415, 'unsupported_media_type', 'Send a JSON request.');
        }
        body = await readBody(request);
        if (body === null) return error(413, 'request_too_large', 'The request is too large.');
      }
      const token = await googleToken(await getVercelOidcToken());
      const upstreamUrl = new URL(`/api/v1/${path}/`, settings.TRAVELLER_BACKEND_URL);
      for (const [key, value] of url.searchParams) {
        if (key !== 'route') upstreamUrl.searchParams.append(key, value);
      }

      const headers = new Headers({
        accept: 'application/json',
        'x-serverless-authorization': `Bearer ${token}`,
      });
      const browserCookie = request.headers.get('cookie')?.split(';')
        .map((cookie) => cookie.trim()).find((cookie) => cookie.startsWith(cookieName));
      if (browserCookie) headers.set('cookie', browserCookie);

      if (isPost) {
        headers.set('content-type', 'application/json');
        const clientIp = request.headers.get('x-vercel-forwarded-for');
        if (clientIp) headers.set('x-traveller-client-ip', clientIp);
      }
      const upstream = await fetch(upstreamUrl, {
        method: request.method,
        headers,
        body,
        redirect: 'error',
        signal: AbortSignal.timeout(230000),
      });

      const contentType = upstream.headers.get('content-type') ?? '';
      if (!contentType.startsWith('application/json')) {
        console.error('Traveller Cloud Run response was not JSON', upstream.status);
        return error(502, 'bad_gateway', 'The hosted backend did not return JSON.');
      }
      const responseHeaders = new Headers({
        'cache-control': 'private, no-store',
        'content-type': contentType,
      });
      if (upstream.headers.has('retry-after')) {
        responseHeaders.set('retry-after', upstream.headers.get('retry-after'));
      }
      for (const cookie of upstream.headers.getSetCookie()) {
        if (cookie.startsWith(cookieName)) responseHeaders.append('set-cookie', cookie);
      }
      const paginated = path === 'reference-cases' || path.endsWith('/messages');
      if (!isPost && upstream.ok && paginated) {
        const data = await upstream.json();
        for (const key of ['next', 'previous']) {
          if (data[key]) {
            const link = new URL(data[key]);
            data[key] = new URL(link.pathname + link.search, url.origin).href;
          }
        }
        return Response.json(data, { status: upstream.status, headers: responseHeaders });
      }
      return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
    } catch (failure) {
      console.error('Traveller hosted API request failed', failure?.name ?? 'Error');
      return error(502, 'bad_gateway', 'The hosted backend is unavailable.');
    }
  },
};

async function readBody(request) {
  if (Number(request.headers.get('content-length')) > maxBodyBytes) return null;
  const reader = request.body?.getReader();
  if (!reader) return new Uint8Array();
  const contents = new Uint8Array(maxBodyBytes);
  let length = 0;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return contents.subarray(0, length);
    if (length + value.length > maxBodyBytes) {
      await reader.cancel();
      return null;
    }
    contents.set(value, length);
    length += value.length;
  }
}
