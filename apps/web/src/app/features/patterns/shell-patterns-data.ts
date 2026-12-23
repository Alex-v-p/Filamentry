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
  kind: 'active',
  link: '/printer',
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

function input(snapshot: PrinterSnapshot | null | undefined): PrinterStatusInput {
  return { serverReachable: true, snapshot, nowMs: NOW };
}

export const STATUS_EXAMPLES: readonly { when: string; input: PrinterStatusInput }[] = [
  {
    when: 'Filamentry can’t be reached',
    input: {
      ...input({ ...IDLE, lastStatusAt: '2026-01-15T18:16:00+01:00' }),
      serverReachable: false,
    },
  },
  {
    when: 'Can’t be reached, and the printer was never heard',
    input: { ...input(undefined), serverReachable: false },
  },
  {
    when: 'Last heard on another day',
    input: input({ ...IDLE, lastStatusAt: '2026-01-14T18:16:00+01:00' }),
  },
  {
    when: 'Never set up. Opens the printer settings.',
    input: input(null),
  },
  {
    when: 'You paused it',
    input: input({ ...IDLE, watchingPausedUntil: '2026-01-15T20:20:00+01:00' }),
  },
  {
    when: 'Nothing received yet',
    input: input({ ...IDLE, lastStatusAt: null }),
  },
  {
    when: 'No answer for 30 s. No percentage.',
    input: input({ ...IDLE, lastStatusAt: '2026-01-15T18:21:00+01:00' }),
  },
  {
    when: 'The printer sent something new',
    input: input({ ...IDLE, state: 'unrecognised' }),
  },
  {
    when: 'Before the first layer',
    input: input({ ...IDLE, state: 'preparing', printName: 'Test clip' }),
  },
  {
    when: 'While it prints and answers',
    input: input({
      ...IDLE,
      state: 'printing',
      percent: 24,
      finishAt: '2026-01-15T20:01:00+01:00',
    }),
  },
  {
    when: 'Paused at the printer',
    input: input({ ...IDLE, state: 'paused' }),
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
    when: 'Failed while there was no contact: the moment it was found out',
    input: input({
      ...IDLE,
      lastPrint: {
        result: 'failed',
        endedAt: '2026-01-15T18:36:00+01:00',
        name: 'Test clip',
        alertHandled: false,
        endSeen: false,
      },
    }),
  },
  {
    when: 'Finished while there was no contact',
    input: input({
      ...IDLE,
      lastPrint: {
        result: 'finished',
        endedAt: '2026-01-15T19:10:00+01:00',
        name: 'Test clip',
        alertHandled: true,
        endSeen: false,
      },
    }),
  },
  {
    when: 'For 1 hour',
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
  {
    when: 'For 1 hour',
    input: input({
      ...IDLE,
      lastPrint: {
        result: 'cancelled',
        endedAt: '2026-01-15T18:52:00+01:00',
        name: 'Two-tone label',
        alertHandled: true,
      },
    }),
  },
  {
    when: 'For 1 hour',
    input: input({
      ...IDLE,
      lastPrint: {
        result: 'unknown',
        endedAt: '2026-01-15T19:31:00+01:00',
        name: 'Test clip',
        alertHandled: true,
      },
    }),
  },
  {
    when: 'Nothing of the above',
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
    when: 'Nobody saw the end',
    input: input({
      ...IDLE,
      lastPrint: {
        result: 'finished',
        endedAt: '2026-01-15T18:36:00+01:00',
        name: 'Test clip',
        alertHandled: true,
        endSeen: false,
      },
    }),
  },
  {
    when: 'An hour after a print with an unknown result: the first moment the printer was seen again',
    input: input({
      ...IDLE,
      lastPrint: {
        result: 'unknown',
        endedAt: '2026-01-15T17:31:00+01:00',
        name: 'Test clip',
        alertHandled: true,
        firstAfterAt: '2026-01-15T17:52:00+01:00',
      },
    }),
  },
  {
    when: 'Nobody saw the end, and it can have been the day before',
    input: input({
      ...IDLE,
      lastPrint: {
        result: 'unknown',
        endedAt: '2026-01-13T23:31:00+01:00',
        name: 'Test clip',
        alertHandled: true,
        firstAfterAt: '2026-01-14T18:52:00+01:00',
      },
    }),
  },
  {
    when: 'First second after opening the app (G61.9)',
    input: input(undefined),
  },
];
