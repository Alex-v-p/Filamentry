import { isStatusLost, lastReadings } from './last-status';
import { PAGE } from './page-testing';
import type { PrinterData, PrinterPageData } from './page-types';

const SEEN = '2026-01-15T17:16:00Z';

const SEEN_MS = Date.parse(SEEN);

function pageWith(status: object, changes: Partial<PrinterPageData> = {}): PrinterPageData {
  const printer = {
    status: { observed_at: SEEN, ...status },
    nozzle_c: { state: 'fresh', value: 235 },
    bed_c: { state: 'fresh', value: 76 },
    printer_eta_at: '2026-01-15T18:01:00Z',
  } as unknown as PrinterData;

  return { ...PAGE, state: 'printing', progress_pct: 24, printer, ...changes };
}

describe('whether the status is lost', () => {
  it('follows the server, and gets lost on this screen after 30 s without a newer one', () => {
    const fresh = pageWith({ state: 'fresh', value: 'printing' });

    expect(isStatusLost(fresh, SEEN_MS + 30_000)).toBe(false);
    expect(isStatusLost(fresh, SEEN_MS + 31_000)).toBe(true);
    expect(isStatusLost(pageWith({ state: 'stale' }), SEEN_MS)).toBe(true);
  });

  it('takes a code it doesn’t know as a status', () => {
    const last_known = { received_at: SEEN } as PrinterPageData['last_known'];

    expect(isStatusLost(pageWith({ state: 'unknown' }, { last_known }), SEEN_MS)).toBe(false);
  });
});

describe('the last readings', () => {
  it('come from the last answer when the server had nothing lost to report', () => {
    expect(lastReadings(pageWith({ state: 'fresh', value: 'printing' }))).toEqual({
      receivedAt: SEEN,
      status: 'printing',
      progressPct: 24,
      finishAt: '2026-01-15T18:01:00Z',
      nozzleC: 235,
      bedC: 76,
    });
  });
});
