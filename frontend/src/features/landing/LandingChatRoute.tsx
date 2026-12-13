import { useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router';
import { ChatPage } from '../Chat';

/** Transfer a draft only; the existing composer is the sole submit path. */
export function LandingChatRoute() {
  const location = useLocation();
  const navigate = useNavigate();
  const [initialDraft] = useState(() => {
    const state: unknown = location.state;
    if (typeof state === 'object' && state !== null && 'landingDraft' in state &&
        typeof state.landingDraft === 'string') {
      return state.landingDraft.trim().slice(0, 2000);
    }
    return '';
  });

  useEffect(() => {
    // Remove the one-time handoff from browser history; a reload must not
    // recreate or resend a request that was already submitted.
    if (location.state && typeof location.state === 'object' && 'landingDraft' in location.state) {
      void navigate(location.pathname + location.search + location.hash, {
        replace: true,
        state: null,
      });
    }
  }, [location.pathname, location.search, location.hash, location.state, navigate]);

  return <ChatPage initialDraft={initialDraft} />;
}
