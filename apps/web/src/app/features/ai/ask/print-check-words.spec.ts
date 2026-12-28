import {
  PrintCheck,
  ownerPrintReport,
  printCheckTitle,
  printHasEnded,
  printerReport,
  problemWords,
} from './print-check-words';

const UNKNOWN: PrintCheck = {
  title: 'printer_unknown',
  about: null,
  coverage: null,
  earlier_problems: [],
  has_picture: false,
  may_say_nothing_unusual: false,
  ended: null,
  not_checked_since: null,
  nothing_new_since: null,
  open_problems: [],
  picture_taken_at: null,
  printer: {
    ended_at: null,
    is_fresh: false,
    last_status_at: null,
    percent: null,
    says: 'unknown',
  },
};

describe('a saved print check', () => {
  it('distinguishes no printer, unknown status and a checked picture', () => {
    expect(printCheckTitle({ ...UNKNOWN, title: 'no_printer' })).toBe(
      'I can’t tell, no printer is connected',
    );
    expect(printCheckTitle(UNKNOWN)).toBe('I can’t tell what the printer does');
    expect(printCheckTitle({ ...UNKNOWN, title: 'nothing_seen' })).toBe(
      'I can’t tell, this print isn’t checked',
    );
  });

  it('uses the time of a stale status and leaves unknown progress out', () => {
    const printer = {
      ...UNKNOWN.printer,
      says: 'printing' as const,
      last_status_at: '2026-01-15T17:21:00Z',
    };

    expect(printerReport({ ...UNKNOWN, printer })).toBe('At 18:21 the printer reported printing.');
    expect(printerReport({ ...UNKNOWN, printer: { ...printer, percent: 28 } })).toBe(
      'At 18:21 the printer reported printing, 28 %.',
    );
  });

  it('omits current printer progress from an ended print’s evidence', () => {
    expect(
      printerReport({
        ...UNKNOWN,
        printer: {
          ended_at: '2026-01-15T17:00:00Z',
          is_fresh: true,
          last_status_at: '2026-01-15T17:21:00Z',
          percent: 84,
          says: 'printing',
        },
      }),
    ).toBeNull();
  });

  it('uses the historical failure and the first status after an unseen end', () => {
    const ended: NonNullable<PrintCheck['ended']> = {
      name: 'Clip',
      result: 'failed',
      owner_result: null,
      end_seen: false,
      last_printing_at: '2026-01-15T17:31:00Z',
      first_after_at: '2026-01-15T17:36:00Z',
    };

    const check: PrintCheck = {
      ...UNKNOWN,
      ended,
      printer: { ...UNKNOWN.printer, percent: 51, says: 'failed' },
    };

    expect(printHasEnded(check)).toBe(true);
    expect(printerReport(check)).toBe('Failed at 51 %, before 18:36.');
    expect(printerReport({ ...check, ended: { ...ended, result: 'unknown' } })).toBe(
      'Its end wasn’t seen, result unknown.',
    );
  });

  it.each(['failed', null] as const)(
    'attributes a hand-logged failure to the owner (%s)',
    (recorded) => {
      const check: PrintCheck = {
        ...UNKNOWN,
        ended: {
          name: 'Clip',
          result: 'failed',
          owner_result: recorded,
          end_seen: true,
          last_printing_at: null,
          first_after_at: '2026-01-15T17:20:00Z',
        },
      };

      expect(ownerPrintReport(check)).toBe('Failed at 18:20.');
      expect(printerReport(check)).toBeNull();
    },
  );

  it('names a handled finding as earlier and keeps its time', () => {
    expect(
      problemWords(
        {
          alert_id: 'alert',
          kind: 'lifted_corner',
          handling: 'looks_fine',
          is_in_newest_check: false,
          last_seen_at: '2026-01-15T17:11:00Z',
        },
        true,
      ),
    ).toBe('Earlier: a possible lifted corner at 18:11, you said it looks fine');
  });
});
