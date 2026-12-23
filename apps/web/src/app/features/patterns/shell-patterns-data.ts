/** The synthetic data of boards P9.10, P10, P11 and P15. */
import type { PageInfo } from '../../core/shell/page-info';
import type {
  PrinterSnapshot,
  PrinterStatus,
  PrinterStatusInput,
} from '../../core/shell/printer-status';

/** Thursday 15 January 2026, 19:40 in Brussels. */
export const NOW = Date.parse('2026-01-15T19:40:00+01:00');

export const LOADED_AT = NOW - 4 * 60_000;

export const PRINTING_STATUS: PrinterStatus = {
  icon: 'printer',
  title: 'Printing, 24 %',
  detail: 'done about 19:01',
};

export const LIBRARY_BAR: PageInfo = {
  title: 'Library',
  kind: 'main',
  destination: 'library',
  actions: [{ icon: 'plus', label: 'Add model' }],
};

export const MODEL_BAR: PageInfo = {
  title: 'Split Ethernet sleeve',
  kind: 'inside',
  destination: 'library',
  up: '/',
  actions: [{ icon: 'more', label: 'More' }],
};

const IDLE: PrinterSnapshot = {
  watchingPausedUntil: null,
  lastStatusAt: new Date(NOW).toISOString(),
  hasFreeConnection: true,
  state: 'idle',
  percent: null,
  finishAt: null,
  printName: null,
  lastPrint: null,
};

function input(snapshot: PrinterSnapshot | null): PrinterStatusInput {
  return { serverReachable: true, serverSeenAtMs: null, snapshot, nowMs: NOW };
}

export const STATUS_EXAMPLES: readonly { when: string; input: PrinterStatusInput }[] = [
  {
    when: 'While it prints and answers',
    input: input({
      ...IDLE,
      state: 'printing',
      percent: 24,
      finishAt: '2026-01-15T19:01:00+01:00',
    }),
  },
  {
    when: 'Connected, nothing printing',
    input: input({
      ...IDLE,
      lastPrint: {
        result: 'finished',
        endedAt: '2026-01-15T00:33:00+01:00',
        name: 'Test clip',
        alertHandled: true,
      },
    }),
  },
  {
    when: 'No answer for 30 s. No percentage.',
    input: input({ ...IDLE, lastStatusAt: '2026-01-15T18:21:00+01:00' }),
  },
  {
    when: 'Until you handle the alert or print again',
    input: input({
      ...IDLE,
      lastPrint: {
        result: 'failed',
        endedAt: '2026-01-15T18:36:00+01:00',
        name: 'Test clip',
        alertHandled: false,
      },
    }),
  },
  {
    when: 'For 1 hour, or until the next print starts',
    input: input({
      ...IDLE,
      lastPrint: {
        result: 'finished',
        endedAt: '2026-01-15T19:30:00+01:00',
        name: 'Test clip',
        alertHandled: true,
      },
    }),
  },
  { when: 'Never set up', input: input(null) },
];
