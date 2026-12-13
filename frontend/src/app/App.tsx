import { Compass } from 'lucide-react';
import { useLayoutEffect, useRef } from 'react';
import {
  Link,
  NavLink,
  Outlet,
  ScrollRestoration,
  createBrowserRouter,
  useLocation,
} from 'react-router';
import { LandingChatRoute } from '../features/landing/LandingChatRoute';
import { SystemStatusPage } from '../features/SystemStatus';

function Layout() {
  const { pathname } = useLocation();
  const main = useRef<HTMLElement>(null);
  const lastPath = useRef(pathname);
  const immersive = pathname === '/chat' || pathname.startsWith('/chat/');
  const showSiteChrome = !immersive && pathname !== '/';
  useLayoutEffect(() => {
    if (lastPath.current !== pathname)
      main.current?.focus({ preventScroll: true });
    lastPath.current = pathname;
  }, [pathname]);

  return (
    <>
      <a href="#main-content" className="skip-link">
        Skip to content
      </a>
      {showSiteChrome && (
        <header className="site-header">
          <div className="nav-wrap">
            <Link to="/" className="brand" aria-label="Traveller home">
              <Compass size={21} />
              Traveller
            </Link>
            <nav className="site-nav" aria-label="Main">
              <NavLink to="/chat">Chat</NavLink>
              <NavLink to="/status">Status</NavLink>
            </nav>
          </div>
        </header>
      )}
      <main
        id="main-content"
        className={
          immersive
            ? 'h-dvh overflow-hidden max-[1000px]:h-auto max-[1000px]:overflow-visible'
            : undefined
        }
        tabIndex={-1}
        ref={main}
      >
        <Outlet />
      </main>
      {showSiteChrome && (
        <footer className="site-footer">
          <div className="page">
            <p>A travel-planning prototype · Project VS, TU Berlin</p>
            <span>
              <Link to="/status">System status</Link>
            </span>
          </div>
        </footer>
      )}
      <ScrollRestoration getKey={(location) => location.pathname} />
    </>
  );
}

export const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { index: true, lazy: async () => ({ Component: (await import('../features/landing/LandingPage')).LandingPage }) },
      { path: 'chat', element: <LandingChatRoute /> },
      { path: 'status', element: <SystemStatusPage /> },
      {
        path: '*',
        element: (
          <section className="page system-page">
            <h1>Page unavailable</h1>
            <p>
              <Link to="/status">Open system status</Link>
            </p>
          </section>
        ),
      },
    ],
  },
]);
