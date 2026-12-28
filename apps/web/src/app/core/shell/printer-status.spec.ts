import { LastPrint, PrinterSnapshot, printerStatus } from './printer-status';

const NOW = Date.parse('2026-01-15T19:40:00+01:00');

const HEARD = '2026-01-15T19:39:50+01:00';

const IDLE: PrinterSnapshot = {
  watchingPausedUntil: null,
  lastStatusAt: HEARD,
  hasFreeConnection: true,
  state: 'idle',
  percent: null,
  finishAt: null,
  printName: null,
  lastPrint: null,
};

function lines(changes: Partial<PrinterSnapshot> | null, serverReachable = true) {
  const status = printerStatus({
    serverReachable,
    snapshot: changes === null ? null : { ...IDLE, ...changes },
    nowMs: NOW,
  });

  return [status.title, status.detail];
}

function ended(result: LastPrint['result'], endedAt: string, alertHandled = false): LastPrint {
  return { result, endedAt: `${endedAt}+01:00`, name: 'Test clip', alertHandled };
}

describe('printerStatus', () => {
  it('says unknown with the last time seen while the server is unreachable', () => {
    expect(lines({ state: 'printing', percent: 24 }, false)).toEqual([
      'Status unknown',
      'last seen 19:39',
    ]);
  });

  it('gives no last seen when the printer was never heard', () => {
    expect(lines(null, false)).toEqual(['Status unknown', null]);
    expect(lines({ lastStatusAt: null }, false)).toEqual(['Status unknown', null]);
  });

  it('gives the date of a time on another day', () => {
    expect(lines({ lastStatusAt: '2026-01-09T12:00:00+01:00' })).toEqual([
      'Status unknown',
      'last seen Fri 9 Jan',
    ]);
    expect(lines({ lastPrint: ended('failed', '2026-01-09T12:00:00') })[1]).toBe('on Fri 9 Jan');
  });

  it('says before for an end that nobody saw', () => {
    const unseen = (result: LastPrint['result'], endedAt: string) => ({
      ...ended(result, endedAt),
      endSeen: false,
    });

    expect(lines({ lastPrint: unseen('failed', '2026-01-15T18:36:00') })).toEqual([
      'Print failed',
      'before 18:36',
    ]);
    expect(lines({ lastPrint: unseen('finished', '2026-01-15T19:10:00') })).toEqual([
      'Finished',
      'before 19:10',
    ]);
    expect(lines({ lastPrint: unseen('cancelled', '2026-01-15T19:10:00') })).toEqual([
      'Cancelled',
      'before 19:10',
    ]);
    expect(lines({ lastPrint: unseen('finished', '2026-01-15T18:36:00') })).toEqual([
      'Idle',
      'last print ended before 18:36',
    ]);
  });

  it('asks for a printer when none is set up', () => {
    expect(lines(null)).toEqual(['No printer connected', 'set in the server’s .env file']);
    expect(printerStatus({ snapshot: null, nowMs: 0, serverReachable: true }).link).toBe(
      '/settings/printer',
    );
  });

  it('shows the pause in watching, but not one that has passed', () => {
    expect(lines({ watchingPausedUntil: '2026-01-15T20:20:00+01:00' })).toEqual([
      'Not watching',
      'paused until 20:20',
    ]);
    expect(lines({ watchingPausedUntil: '2026-01-15T19:20:00+01:00' })[0]).toBe('Idle');
  });

  it('says how long a pause lasts when nobody set an end', () => {
    expect(lines({ watchingPaused: true })).toEqual(['Not watching', 'until you turn it on']);
  });

  it('is connecting until the first status arrives', () => {
    expect(lines({ lastStatusAt: null })).toEqual(['Connecting', 'to the printer']);
  });

  it('turns unknown after 30 s without status, or without a free connection', () => {
    expect(lines({ lastStatusAt: '2026-01-15T19:39:30+01:00' })[0]).toBe('Idle');
    expect(lines({ lastStatusAt: '2026-01-15T19:39:29+01:00' })).toEqual([
      'Status unknown',
      'last seen 19:39',
    ]);
    expect(lines({ hasFreeConnection: false })[0]).toBe('Status unknown');
  });

  it('does not guess a state code it does not know', () => {
    expect(lines({ state: 'unrecognised' })).toEqual(['State unknown', 'code not recognised']);
  });

  it('names the print being prepared', () => {
    expect(lines({ state: 'preparing', printName: 'Cable comb' })).toEqual([
      'Preparing',
      'Cable comb',
    ]);
  });

  it('shows the progress and the finish time of a print', () => {
    const printing = { state: 'printing', finishAt: '2026-01-15T20:01:00+01:00' } as const;

    expect(lines({ ...printing, percent: 24 })).toEqual(['Printing, 24 %', 'done about 20:01']);
    expect(lines({ ...printing, percent: null })).toEqual(['Printing', 'progress unknown']);
    expect(lines({ ...printing, percent: 0, finishAt: null })).toEqual([
      'Printing, 0 %',
      'finish time unknown',
    ]);
  });

  it('asks for the owner while paused', () => {
    expect(lines({ state: 'paused' })).toEqual(['Paused', 'needs you']);
  });

  it('keeps a failure until its alert is handled, but a running print goes first', () => {
    const failure = ended('failed', '2026-01-15T18:36:00');

    expect(lines({ lastPrint: failure })).toEqual(['Print failed', 'at 18:36']);
    expect(lines({ lastPrint: failure, state: 'printing', percent: 3 })[0]).toBe('Printing, 3 %');
    expect(lines({ lastPrint: { ...failure, alertHandled: true } })[0]).toBe('Idle');
  });

  it('shows how the last print ended for one hour', () => {
    expect(lines({ lastPrint: ended('finished', '2026-01-15T19:30:00') })).toEqual([
      'Finished 19:30',
      'Test clip',
    ]);
    expect(lines({ lastPrint: ended('cancelled', '2026-01-15T18:52:00') })).toEqual([
      'Cancelled 18:52',
      'Test clip',
    ]);
    expect(lines({ lastPrint: ended('unknown', '2026-01-15T19:31:00') })).toEqual([
      'Ended, result unknown',
      'after 19:31',
    ]);
    expect(lines({ lastPrint: ended('finished', '2026-01-15T18:40:00') })[0]).toBe('Idle');
  });

  describe('an hour after an end that nobody saw', () => {
    const between = (
      result: LastPrint['result'],
      lastPrintingAt: string | null,
      firstAfterAt: string | null,
    ): LastPrint => ({
      ...ended(result, (result === 'unknown' ? lastPrintingAt : firstAfterAt)!),
      endSeen: false,
      lastPrintingAt: lastPrintingAt && `${lastPrintingAt}+01:00`,
      firstAfterAt: firstAfterAt && `${firstAfterAt}+01:00`,
    });

    it.each(['unknown', 'finished', 'cancelled'] as const)(
      'says before when the printer was seen after a print that is %s',
      (result) => {
        const lastPrint = between(result, '2026-01-15T17:31:00', '2026-01-15T17:52:00');

        expect(lines({ lastPrint })).toEqual(['Idle', 'last print ended before 17:52']);
      },
    );

    it('gives only the day when it certainly ended on that day', () => {
      const lastPrint = between('unknown', '2026-01-09T00:00:00', '2026-01-09T23:59:00');

      expect(lines({ lastPrint })[1]).toBe('last print ended Fri 9 Jan');
    });

    it('gives the day and time when it can have been an earlier day', () => {
      const overnight = between('unknown', '2026-01-08T23:59:00', '2026-01-09T18:52:00');
      const withoutStart = between('finished', null, '2026-01-09T18:52:00');

      expect(lines({ lastPrint: overnight })[1]).toBe('last print ended before Fri 9 Jan, 18:52');
      expect(lines({ lastPrint: withoutStart })[1]).toBe(
        'last print ended before Fri 9 Jan, 18:52',
      );
    });

    it('says no moment when it is not known when the printer was seen after it', () => {
      const lastPrint = between('unknown', '2026-01-15T17:31:00', null);

      expect(lines({ lastPrint })).toEqual(['Idle', null]);
    });
  });

  it('dates the last print that ended on another day', () => {
    expect(lines({ lastPrint: ended('finished', '2026-01-15T00:33:00') })).toEqual([
      'Idle',
      'last print ended 00:33',
    ]);
    expect(lines({ lastPrint: ended('finished', '2026-01-09T12:00:00') })).toEqual([
      'Idle',
      'last print ended Fri 9 Jan',
    ]);
    expect(lines({})).toEqual(['Idle', null]);
  });
});

describe('printerStatus presentation', () => {
  function status(snapshot: PrinterSnapshot | null | undefined, serverReachable = true) {
    return printerStatus({ serverReachable, snapshot, nowMs: NOW });
  }

  it('opens the printer settings only while no printer is set up', () => {
    expect(status(null).link).toBe('/settings');
    expect(status(IDLE).link).toBe('/printer');
    expect(status(null, false).link).toBe('/printer');
  });

  it('marks only the unknown states as unknown', () => {
    const lost = ended('unknown', '2026-01-15T19:31:00');

    expect(status(IDLE, false).kind).toBe('unknown');
    expect(status({ ...IDLE, state: 'unrecognised' }).kind).toBe('unknown');
    expect(status({ ...IDLE, lastPrint: lost }).kind).toBe('unknown');
    expect(status({ ...IDLE, state: 'paused' }).kind).toBe('active');
  });

  it('is loading, not without a printer, before the first answer', () => {
    expect(status(undefined).kind).toBe('loading');
    expect(status(null).kind).toBe('no-printer');
  });
});
