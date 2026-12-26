import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { Clock } from '../../../core/format/clock';
import { PRINTER_STATUS_SOURCE } from '../../../core/shell/shell-sources';
import { SampleClock } from './sample-clock';

const REAL_NOW = Date.parse('2026-12-24T12:00:00Z');

const RECORDING_NOW = Date.parse('2026-01-15T17:16:00Z');

describe('the clock of a sample weighing', () => {
  let clock: SampleClock;

  beforeEach(() => {
    const snapshot = signal({ clockOffsetMs: RECORDING_NOW - REAL_NOW });

    TestBed.configureTestingModule({
      providers: [
        { provide: Clock, useValue: { now: signal(REAL_NOW) } },
        { provide: PRINTER_STATUS_SOURCE, useValue: { snapshot } },
      ],
    });
    clock = TestBed.inject(SampleClock);
  });

  it('is that of the recording for a weighing that came with the demo', () => {
    expect(clock.nowFor(true, '2026-01-13T17:16:00Z')).toBe(RECORDING_NOW);
  });

  it('is the real one for what the owner weighed, also on a sample spool', () => {
    expect(clock.nowFor(true, '2026-12-23T12:00:00Z')).toBe(REAL_NOW);
  });

  it('is the real one for your own spool', () => {
    expect(clock.nowFor(false, '2026-01-13T17:16:00Z')).toBe(REAL_NOW);
  });
});
