import { Button } from '@astryxdesign/core/Button';
import { TextArea } from '@astryxdesign/core/TextArea';
import { Theme } from '@astryxdesign/core/theme';
import { neutralTheme } from '@astryxdesign/theme-neutral/built';
import { ArrowUpRight, MapPin, Route, Wallet } from 'lucide-react';
import { useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import '@astryxdesign/core/astryx.css';
import '@astryxdesign/theme-neutral/theme.css';

const examples = [
  'A long weekend in Lisbon',
  'Visit Rome on a budget',
  'A week exploring northern Italy',
];

export function LandingPage() {
  const [draft, setDraft] = useState('');
  const composer = useRef<HTMLTextAreaElement>(null);
  const navigate = useNavigate();

  function reviewRequest() {
    const message = draft.trim();
    if (message) navigate('/chat', { state: { landingDraft: message } });
  }

  return (
    <Theme theme={neutralTheme} mode="light">
      <section className="mx-auto flex min-h-[min(760px,85vh)] w-full max-w-[1080px] flex-col justify-center px-6 py-16 sm:px-12 sm:py-24">
        <div className="mx-auto w-full max-w-3xl text-center">
          <p className="mb-5 text-xs font-semibold tracking-[.18em] text-teal uppercase">
            Your AI travel planner
          </p>
          <h1 className="font-display text-[clamp(3rem,7vw,5.5rem)] leading-[.99] tracking-tight text-ink">
            Every journey starts with an idea.
          </h1>
          <p className="mx-auto mt-6 max-w-xl text-base leading-relaxed text-muted sm:text-lg">
            Explore routes and places, build a travel plan, and keep track of
            your journey in one workspace.
          </p>
          <form
            className="mt-10 rounded-[24px] border border-line bg-surface p-5 text-left shadow-sm sm:p-6"
            onSubmit={(event) => {
              event.preventDefault();
              reviewRequest();
            }}
          >
            <TextArea
              ref={composer}
              label="Where would you like to go?"
              placeholder="Tell us where you want to go, when, or what you have in mind…"
              rows={3}
              value={draft}
              onChange={setDraft}
              htmlMaxLength={2000}
            />
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm text-muted">
                Review your request in the planner before sending.
              </p>
              <Button
                label="Review in planner"
                variant="primary"
                type="submit"
                isDisabled={!draft.trim()}
              />
            </div>
          </form>
          <div className="mt-5 flex flex-wrap justify-center gap-2" aria-label="Example travel ideas">
            {examples.map((example) => (
              <Button
                key={example}
                label={example}
                onClick={() => {
                  setDraft(example);
                  composer.current?.focus();
                }}
              />
            ))}
          </div>
          <Link className="mt-7 inline-flex items-center gap-1 text-sm font-semibold text-teal underline-offset-4 hover:underline" to="/chat">
            Open the planner directly <ArrowUpRight size={16} aria-hidden="true" />
          </Link>
        </div>
        <div className="mt-16 grid gap-5 border-t border-line pt-7 sm:grid-cols-3">
          {[
            { Icon: Route, title: 'Find connections', description: 'Compare the available ways to get there.' },
            { Icon: MapPin, title: 'Build your itinerary', description: 'Collect places and plan your days on the map.' },
            { Icon: Wallet, title: 'Understand the costs', description: 'See the costs and estimates available for your plan.' },
          ].map(({ Icon, title, description }) => (
            <article key={title} className="flex items-start gap-3">
              <span className="rounded-xl bg-mint p-3 text-teal"><Icon size={20} aria-hidden="true" /></span>
              <div>
                <h2 className="font-sans text-sm font-semibold leading-normal tracking-normal text-ink">{title}</h2>
                <p className="mt-1 text-sm text-muted">{description}</p>
              </div>
            </article>
          ))}
        </div>
        <p className="mt-8 text-center text-xs text-muted">
          Accounts, saved trips and personal preferences are planned features.
          Start planning without an account today.
        </p>
      </section>
    </Theme>
  );
}
