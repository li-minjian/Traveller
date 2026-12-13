export type TimelineWheel = {
  deltaX: number;
  deltaY: number;
  /** WheelEvent.deltaMode: 0 = pixels, 1 = lines, 2 = pages. */
  deltaMode: number;
  shiftKey: boolean;
  ctrlKey: boolean;
  scrollLeft: number;
  scrollWidth: number;
  clientWidth: number;
};

/**
 * Where the day timeline should scroll to for a wheel gesture, or null when the
 * event should keep its native behaviour.
 *
 * A plain vertical wheel moves the strip sideways so the user does not need
 * Shift. Horizontal trackpad gestures, Shift/Ctrl held (browser scrolling and
 * zoom) and a strip that does not overflow stay native. At either end the
 * wheel is left alone so it can scroll the page instead of being swallowed.
 */
export function timelineScrollLeft(input: TimelineWheel): number | null {
  const { deltaX, deltaY, scrollLeft, scrollWidth, clientWidth } = input;
  if (input.ctrlKey || input.shiftKey) return null;
  if (scrollWidth <= clientWidth) return null;
  if (Math.abs(deltaX) >= Math.abs(deltaY)) return null;
  const unit =
    input.deltaMode === 1 ? 16 : input.deltaMode === 2 ? clientWidth : 1;
  const max = scrollWidth - clientWidth;
  const next = Math.min(max, Math.max(0, scrollLeft + deltaY * unit));
  return next === scrollLeft ? null : next;
}
