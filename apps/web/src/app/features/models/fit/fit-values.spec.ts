import { describe, expect, it } from 'vitest';

import type { Revision } from '../data/model-types';
import { FitValues, farOff, firstValues, fitBody } from './fit-values';

function revision(change: Partial<Revision> = {}): Revision {
  return {
    note: 'Snug',
    fit: null,
    is_in_use: false,
    size: { measured: null },
    ...change,
  } as Revision;
}

const PRINTS = [{ id: 'p2', day: '2026-01-12' }];

const FILE = { x: 25, y: 27, z: 12 };

function values(change: Partial<FitValues>): FitValues {
  return { ...firstValues(revision(), PRINTS, false, '2026-01-20'), ...change };
}

describe('"Did it fit?"', () => {
  it('opens without an answer, with the newest print and the note of the revision', () => {
    const first = firstValues(revision(), PRINTS, true, '2026-01-20');

    expect(first.verdict).toBeNull();
    expect(first.printId).toBe('p2');
    expect(first.date).toBe('2026-01-12');
    expect(first.note).toBe('Snug');
    expect(first.useNow).toBe(false);
  });

  it('keeps what was stored when the answer is "Not checked"', () => {
    const body = fitBody(values({ verdict: 'untested', note: 'typed', x: '3' }), 4);

    expect(body).toEqual({ version: 4, verdict: 'untested', reasons: [], use_now: false });
  });

  it('sends reasons only with a poor fit, and "use" only with a fit', () => {
    const poor = values({ verdict: 'poor_fit', tooTight: true, useNow: true });
    const fits = values({ verdict: 'fit_confirmed', tooTight: true, useNow: true });

    expect(fitBody(poor, 1)).toMatchObject({ reasons: ['too_tight'], use_now: false });
    expect(fitBody(fits, 1)).toMatchObject({ reasons: [], use_now: true });
  });

  it('asks about another unit only when that explains the difference', () => {
    expect(farOff(values({ x: '25' }), FILE)).toBeNull();
    expect(farOff(values({ x: '1' }), FILE)).toEqual({ kind: 'convert', factor: 25.4 });
    expect(farOff(values({ x: '2,5', y: '2.7' }), FILE)).toEqual({ kind: 'convert', factor: 10 });
    expect(farOff(values({ x: '40' }), FILE)).toEqual({ kind: 'scaled' });
  });
});
