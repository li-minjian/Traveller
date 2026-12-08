import { useCallback, useEffect, useRef, useState } from 'react';
import type { KeyboardEvent, PointerEvent } from 'react';

/**
 * The three columns of the workspace (chat, plan, map) with two dividers the
 * user can drag. The widths are shares of the whole width, so they survive a
 * resize of the window, and they are remembered in the browser.
 */

export type Columns = { chat: number; plan: number };
type Edge = keyof Columns;

const STORAGE_KEY = 'traveller.chatColumns';
export const DEFAULT_COLUMNS: Columns = { chat: 0.21, plan: 0.45 };
/** Smallest width of each column in pixels. */
const MIN = { chat: 290, plan: 360, map: 300 };
const KEY_STEP = 0.02;

function read(): Columns {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? 'null');
    if (typeof stored === 'object' && stored !== null) {
      const { chat, plan } = stored as Partial<Columns>;
      if (typeof chat === 'number' && typeof plan === 'number' && chat > 0 && plan > 0 && chat + plan < 1)
        return { chat, plan };
    }
  } catch {
    // Without storage the default widths are used.
  }
  return DEFAULT_COLUMNS;
}

function store(columns: Columns) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(columns));
  } catch {
    // Resizing still works for this visit.
  }
}

/** Keeps every column at least as wide as its minimum. */
export function clampColumns(columns: Columns, edge: Edge, width: number): Columns {
  const min = { chat: MIN.chat / width, plan: MIN.plan / width, map: MIN.map / width };
  if (edge === 'chat') {
    const chat = Math.min(Math.max(columns.chat, min.chat), 1 - min.plan - min.map);
    // The plan gives way before the map gets too narrow.
    const plan = Math.min(Math.max(columns.plan, min.plan), 1 - chat - min.map);
    return { chat, plan };
  }
  const plan = Math.min(Math.max(columns.plan, min.plan), 1 - columns.chat - min.map);
  return { chat: columns.chat, plan };
}

export function useColumns() {
  const container = useRef<HTMLDivElement>(null);
  const [columns, setColumns] = useState<Columns>(read);
  const [dragging, setDragging] = useState<Edge | null>(null);

  // The stored/default shares are ideal for a wide window. On a narrow one,
  // bring them back within the minimum widths of the three columns.
  useEffect(() => {
    const box = container.current?.getBoundingClientRect();
    if (!box || box.width === 0) return;
    setColumns((current) => {
      const next = clampColumns(current, 'chat', box.width);
      if (next.chat === current.chat && next.plan === current.plan) return current;
      store(next);
      return next;
    });
  }, []);

  const move = useCallback((edge: Edge, clientX: number) => {
    const box = container.current?.getBoundingClientRect();
    if (!box || box.width === 0) return;
    const share = (clientX - box.left) / box.width;
    setColumns((current) =>
      clampColumns(
        edge === 'chat'
          ? { chat: share, plan: current.plan }
          : { chat: current.chat, plan: share - current.chat },
        edge,
        box.width,
      ),
    );
  }, []);

  // While dragging, the text of the page must not be selected.
  useEffect(() => {
    if (dragging === null) return;
    const previous = document.body.style.userSelect;
    document.body.style.userSelect = 'none';
    return () => {
      document.body.style.userSelect = previous;
    };
  }, [dragging]);

  const handle = useCallback(
    (edge: Edge) => ({
      onPointerDown: (event: PointerEvent<HTMLDivElement>) => {
        event.preventDefault();
        event.currentTarget.setPointerCapture?.(event.pointerId);
        setDragging(edge);
      },
      onPointerMove: (event: PointerEvent<HTMLDivElement>) => {
        if (event.buttons === 1 && event.currentTarget.hasPointerCapture?.(event.pointerId))
          move(edge, event.clientX);
      },
      onPointerUp: () => {
        setDragging(null);
        setColumns((current) => {
          store(current);
          return current;
        });
      },
      // The drag can also end without a pointer-up, e.g. when the window loses focus.
      onLostPointerCapture: () => setDragging(null),
      onDoubleClick: () => {
        setColumns(DEFAULT_COLUMNS);
        store(DEFAULT_COLUMNS);
      },
      onKeyDown: (event: KeyboardEvent<HTMLDivElement>) => {
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        event.preventDefault();
        const step = event.key === 'ArrowLeft' ? -KEY_STEP : KEY_STEP;
        const width = container.current?.getBoundingClientRect().width || 1600;
        setColumns((current) => {
          const next = clampColumns({ ...current, [edge]: current[edge] + step }, edge, width);
          store(next);
          return next;
        });
      },
    }),
    [move],
  );

  return { container, columns, dragging, handle };
}

/** The line between two columns; drag it, or use the arrow keys. */
export function ColumnDivider({
  label,
  position,
  active,
  ...handlers
}: {
  label: string;
  /** Share of the width at which the divider sits. */
  position: number;
  active: boolean;
} & ReturnType<ReturnType<typeof useColumns>['handle']>) {
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuenow={Math.round(position * 100)}
      aria-valuemin={0}
      aria-valuemax={100}
      tabIndex={0}
      title="Drag to resize, double-click to reset"
      className="group absolute top-0 bottom-0 z-40 flex w-[11px] -translate-x-1/2 cursor-col-resize touch-none justify-center outline-none max-[1000px]:hidden"
      style={{ left: `${position * 100}%` }}
      {...handlers}
    >
      <span
        className={`h-full w-[3px] rounded-full transition-colors group-hover:bg-forest/50 group-focus-visible:bg-forest ${
          active ? 'bg-forest' : 'bg-transparent'
        }`}
      />
    </div>
  );
}
