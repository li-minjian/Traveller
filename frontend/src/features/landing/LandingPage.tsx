import { Button } from '@astryxdesign/core/Button';
import { TextArea } from '@astryxdesign/core/TextArea';
import { Theme } from '@astryxdesign/core/theme';
import { neutralTheme } from '@astryxdesign/theme-neutral/built';
import { useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import '@astryxdesign/core/astryx.css';
import '@astryxdesign/theme-neutral/theme.css';
import artwork from './landing-art.svg';
import './landing.css';

const examples = [
  ['Berlin → Lisbon', 'A long weekend in Lisbon from Berlin for two people.'],
  ['Rome on a budget', 'Help me plan a five-day trip to Rome on a budget.'],
  ['Italy by train', 'Plan a week in northern Italy with trains and local food.'],
];

const ideas = [
  {
    art: 'city-art', viewBox: '0 0 700 540', tag: 'City break',
    title: 'Lisbon, slowly.', description: '3 days · Explore the city',
    prompt: 'Plan a long weekend in Lisbon from Berlin, including local transport and places to explore.',
  },
  {
    art: 'coast-art', viewBox: '740 260 780 640', tag: 'Coastal escape',
    title: 'Along the coast.', description: '7 days · A slower pace',
    prompt: 'Plan a week along the Italian coast, with a balance of sightseeing and time to relax.',
  },
  {
    art: 'mountain-art', viewBox: '0 0 700 540', tag: 'Beyond the city',
    title: 'Take the scenic route.', description: '5 days · Travel by rail',
    prompt: 'Plan a scenic journey through the Alps by train with a flexible budget and walking routes.',
  },
];

const steps = [
  ['Tell us about your trip.', 'Share your destination, dates and what you want to experience.'],
  ['Explore your options.', 'Compare the available connections and discover places along the way.'],
  ['Make it your own.', 'Adjust your itinerary, choose the stops that suit you and keep track of estimated costs.'],
];

function Art({ name, viewBox = '0 0 24 24', className, size }: {
  name: string;
  viewBox?: string;
  className?: string;
  size?: number;
}) {
  return (
    <svg className={className} viewBox={viewBox} width={size} height={size}
      preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <use href={artwork + '#' + name} />
    </svg>
  );
}

function WorkspacePreview() {
  return (
    <section className="section product" id="workspace" aria-labelledby="workspace-heading">
      <div className="wrap">
        <div className="section-head">
          <div className="small-index eyebrow">03 / One workspace</div>
          <div>
            <h2 id="workspace-heading">Everything in sight.</h2>
            <p className="body">Your conversation, itinerary, map and cost estimates stay together as you refine the plan.</p>
          </div>
        </div>
        <div className="preview" aria-label="Illustrative workspace preview">
          <div className="preview-col">
            <div className="preview-top"><span>traveller.</span><span>Conversation</span></div>
            <div className="bubble">A weekend in Lisbon from Berlin.</div>
            <p className="reply">Let’s start with your travel dates. Here’s an example connection to explore.</p>
            <div className="flight">
              <small>Illustrative flight option</small>
              <div className="route"><strong>BER</strong><Art name="arrow" size={18} /><strong>LIS</strong></div>
              <small>Berlin to Lisbon · Example only</small>
            </div>
          </div>
          <div className="preview-col">
            <div className="preview-top"><span>Your trip</span><span className="dot" /></div>
            <div className="day-label"><span>Day 1</span><span>Day 2</span><span>Day 3</span></div>
            <div className="timeline">
              <div className="stop"><small>Morning</small><strong>Depart from Berlin</strong><small>Flight connection</small></div>
              <div className="stop"><small>Afternoon</small><strong>Arrive in Lisbon</strong><small>Local transport</small></div>
              <div className="stop"><small>Evening</small><strong>Explore the old town</strong><small>Open idea · Choose a time</small></div>
            </div>
          </div>
          <div className="preview-col">
            <div className="preview-top"><span>Route &amp; costs</span><span>Sample</span></div>
            <div className="map"><Art name="map-art" viewBox="0 0 320 190" /></div>
            <div className="cost-area">
              <div className="cost"><strong>Estimated budget</strong><span>Illustration</span></div>
              <div className="bar" aria-hidden="true" />
              <p>Actual estimates depend on available travel data.</p>
            </div>
          </div>
        </div>
        <div className="preview-note">
          <span>Workspace concept preview · Illustrative content</span>
          <Link className="preview-link" to="/chat">Open the guest planner <Art name="ne" size={12} /></Link>
        </div>
      </div>
    </section>
  );
}

export function LandingPage() {
  const [draft, setDraft] = useState('');
  const composer = useRef<HTMLTextAreaElement>(null);
  const navigate = useNavigate();

  function fillDraft(prompt: string) {
    setDraft(prompt);
    composer.current?.focus();
  }

  return (
    <Theme theme={neutralTheme} mode="light">
      <div className="landing-r2">
        <header className="hero wrap" id="home">
          <Art className="hero-art" name="coast-art" viewBox="0 0 1600 900" />
          <div className="hero-shade" />
          <nav className="hero-nav" aria-label="Main navigation">
            <a className="wordmark" href="#home" aria-label="Traveller home"><Art name="mark" />traveller.</a>
            <div className="navlinks">
              <a href="#ideas">Explore</a>
              <a href="#how">How it works</a>
              <a href="#workspace">The planner</a>
            </div>
            <button className="btn signin" type="button" disabled title="Sign in is planned">
              Sign in <span className="arrow-disc"><Art name="ne" size={15} /></span>
            </button>
          </nav>
          <h1 className="hero-title" aria-label="Where to next?">
            <span>WH<span className="outline-letter">E</span>RE</span><span>TO NEXT?</span>
          </h1>
          <p className="hero-copy"><span className="eyebrow">A different way to travel</span>Every journey begins with an idea.<br />Tell us yours.</p>
          <p className="hero-side">From the first thought to the last stop. Your journey, your choices.</p>
          <div className="composer-wrap" id="plan">
            <form
              className="composer"
              onSubmit={(event) => {
                event.preventDefault();
                const message = draft.trim();
                if (message) void navigate('/chat', { state: { landingDraft: message } });
              }}
            >
              <TextArea
                ref={composer}
                id="landing-request"
                label="What do you have in mind?"
                placeholder="A long weekend in Lisbon, departing from Berlin…"
                containerClassName="composer-field"
                controlClassName="composer-control"
                rows={2}
                value={draft}
                onChange={setDraft}
                htmlMaxLength={2000}
                aria-describedby="landing-draft-hint"
              />
              <div className="composer-bottom">
                <span className="hint" id="landing-draft-hint">Start without an account. Review before sending.</span>
                <button className="send" type="submit" disabled={!draft.trim()}>
                  Start planning <span><Art name="arrow" size={20} /></span>
                </button>
              </div>
            </form>
            <div className="examples" role="group" aria-label="Example prompts">
              {examples.map(([label, prompt]) => (
                <Button key={label} type="button" label={label} onClick={() => fillDraft(prompt)} />
              ))}
            </div>
          </div>
          <div className="hero-caption"><span>01 — The beginning of a journey</span><span>Explore at your own pace</span></div>
        </header>

        <section className="section intro wrap" aria-labelledby="intro-title">
          <div className="index-row">
            <span className="eyebrow subtle">A personal travel planner</span><span className="eyebrow subtle">Traveller / Project VS</span>
          </div>
          <div className="intro-grid">
            <h2 className="wordmark" id="intro-title"><Art name="mark" />traveller.</h2>
            <p>Travel planning should feel like the start of a journey, not another task. <em>Begin with what matters to you</em> and build a plan as you go.</p>
          </div>
        </section>

        <section className="section wrap rule" id="ideas" aria-labelledby="ideas-heading">
          <div className="section-head">
            <div className="small-index eyebrow">01 / A little inspiration</div>
            <div>
              <h2 id="ideas-heading">The world is yours<br />to explore.</h2>
              <p className="body">Not sure where to start? Choose an idea and make it your own. These are sample prompts.</p>
            </div>
          </div>
          <div className="journey-grid">
            {ideas.map(({ art, viewBox, tag, title, description, prompt }) => (
              <button className="journey" type="button" key={title} onClick={() => fillDraft(prompt)}>
                <span className="journey-visual"><Art name={art} viewBox={viewBox} /><span className="tag">{tag}</span></span>
                <span className="journey-label">
                  <span><strong>{title}</strong><span className="journey-description">{description}</span></span>
                  <span className="circle"><Art name="ne" size={17} /></span>
                </span>
              </button>
            ))}
          </div>
        </section>

        <section className="section wrap rule split" id="how" aria-labelledby="how-heading">
          <div className="split-image">
            <Art name="coast-art" viewBox="500 0 1020 900" />
            <div className="photo-meta"><span>Every stop matters</span><span>02 / 03</span></div>
          </div>
          <div>
            <div className="small-index eyebrow">02 / Made around you</div>
            <h2 id="how-heading">From a thought<br />to a real plan.</h2>
            <p className="body">A conversation is all it takes to begin. Traveller brings your connections, places and budget together in a workspace that you can refine.</p>
            {steps.map(([title, detail], index) => (
              <div className="feature-row" key={title}>
                <span className="num">0{index + 1}</span><div><strong>{title}</strong><p>{detail}</p></div>
              </div>
            ))}
            <a className="btn secondary-action" href="#landing-request">
              Plan a journey <Art name="arrow" size={16} />
            </a>
          </div>
        </section>

        <WorkspacePreview />

        <section className="cta" aria-labelledby="cta-heading">
          <Art name="coast-art" viewBox="0 0 1600 900" />
          <div>
            <div className="eyebrow">The next step is yours</div>
            <h2 id="cta-heading">Where will you go?</h2>
            <p>You don’t need to have everything figured out. Start with an idea and see where it takes you.</p>
            <a className="btn" href="#landing-request">
              Start planning <span className="arrow-disc"><Art name="arrow" size={15} /></span>
            </a>
          </div>
        </section>

        <footer className="footer wrap">
          <div className="footer-grid">
            <div>
              <a className="wordmark" href="#home">traveller.</a>
              <p>A travel-planning prototype · Bachelorprojekt Verteilte Systeme, TU Berlin.</p>
            </div>
            <div className="footer-links">
              <div><strong>Explore</strong><a href="#ideas">Travel ideas</a><a href="#how">How it works</a></div>
              <div><strong>Product</strong><a href="#landing-request">Start planning</a><a href="#workspace">Workspace</a></div>
              <div><strong>About</strong><a href="https://github.com/li-minjian/Traveller">GitHub project ↗</a><Link to="/status">System status</Link></div>
            </div>
          </div>
          <div className="footer-bottom"><span>Traveller · 2026</span><span>Illustrative content · No live bookings</span></div>
          <div className="footer-word" aria-hidden="true">traveller.</div>
        </footer>
      </div>
    </Theme>
  );
}
