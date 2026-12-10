// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createMemoryRouter, RouterProvider, useLocation } from 'react-router';
import { LandingPage } from '../src/features/landing/LandingPage';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function Destination() {
  const location = useLocation();
  return <div>{location.state?.landingDraft || 'Empty planner'}</div>;
}

function openLanding() {
  vi.stubGlobal('matchMedia', vi.fn().mockImplementation((query: string) => ({
    matches: false,
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
  })));
  const router = createMemoryRouter([
    { path: '/', element: <LandingPage /> },
    { path: '/chat', element: <Destination /> },
  ]);
  render(<RouterProvider router={router} />);
  return userEvent.setup();
}

describe('Traveller landing page', () => {
  it('passes a trimmed draft to the existing planner without submitting it', async () => {
    const user = openLanding();
    const button = screen.getByRole<HTMLButtonElement>('button', { name: 'Review in planner' });
    expect(button.getAttribute('aria-disabled')).toBe('true');
    await user.click(button);
    expect(screen.getByRole('heading', { name: 'Every journey starts with an idea.' })).toBeTruthy();
    await user.type(screen.getByRole('textbox', { name: 'Where would you like to go?' }), '  Weekend in Rome  ');
    await user.click(button);
    expect(await screen.findByText('Weekend in Rome')).toBeTruthy();
  });

  it('fills and focuses the draft without navigating when a keyboard user selects an example', async () => {
    const user = openLanding();
    const example = screen.getByRole('button', { name: 'A long weekend in Lisbon' });
    const composer = screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'Where would you like to go?' });
    example.focus();
    await user.keyboard('{Enter}');
    expect(composer.value).toBe('A long weekend in Lisbon');
    expect(document.activeElement).toBe(composer);
  });

  it('allows guests to open the planner directly', async () => {
    const user = openLanding();
    await user.click(screen.getByRole('link', { name: 'Open the planner directly' }));
    expect(await screen.findByText('Empty planner')).toBeTruthy();
  });
});
