import { describe, expect, it } from 'vitest';
import {
  timelineScrollLeft,
  type TimelineWheel,
} from '../src/features/chat/timelineScroll';

const wheel = (overrides: Partial<TimelineWheel> = {}): TimelineWheel => ({
  deltaX: 0,
  deltaY: 100,
  deltaMode: 0,
  shiftKey: false,
  ctrlKey: false,
  scrollLeft: 0,
  scrollWidth: 900,
  clientWidth: 300,
  ...overrides,
});

describe('Day timeline wheel', () => {
  it('scrolls sideways for a plain vertical wheel', () => {
    expect(timelineScrollLeft(wheel({ deltaY: 120 }))).toBe(120);
  });

  it('scrolls back up', () => {
    expect(timelineScrollLeft(wheel({ deltaY: -80, scrollLeft: 200 }))).toBe(
      120,
    );
  });

  it('clamps to the end of the strip', () => {
    expect(timelineScrollLeft(wheel({ deltaY: 400, scrollLeft: 500 }))).toBe(
      600,
    );
  });

  it('leaves the wheel alone at the start and the end', () => {
    expect(timelineScrollLeft(wheel({ deltaY: -100 }))).toBeNull();
    expect(
      timelineScrollLeft(wheel({ deltaY: 100, scrollLeft: 600 })),
    ).toBeNull();
  });

  it('leaves non-overflowing strips native', () => {
    expect(
      timelineScrollLeft(wheel({ scrollWidth: 300, clientWidth: 300 })),
    ).toBeNull();
  });

  it('leaves horizontal trackpad gestures native', () => {
    expect(timelineScrollLeft(wheel({ deltaX: 120, deltaY: 30 }))).toBeNull();
  });

  it('leaves Shift and Ctrl gestures native', () => {
    expect(timelineScrollLeft(wheel({ shiftKey: true }))).toBeNull();
    expect(timelineScrollLeft(wheel({ ctrlKey: true }))).toBeNull();
  });

  it('respects line and page delta modes', () => {
    expect(timelineScrollLeft(wheel({ deltaY: 2, deltaMode: 1 }))).toBe(32);
    expect(timelineScrollLeft(wheel({ deltaY: 1, deltaMode: 2 }))).toBe(300);
  });
});
