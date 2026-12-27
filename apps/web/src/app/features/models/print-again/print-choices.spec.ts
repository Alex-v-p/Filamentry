import { describe, expect, it } from 'vitest';

import { closingSentence, hasMistake, ofOtherPlates, startChoices, wishOf } from './print-choices';
import { answerOf } from './print-testing';

const NAMES = { revision: 'b', spool: 'Black E' };

describe('choices of Print again', () => {
  it('keeps what was typed for a plate that was not saved', () => {
    const typed = { 'p1:1': 'a', 'p2:1': 'b', ':1': 'c', p2: 'd' };

    expect(ofOtherPlates(typed, ['p1'])).toEqual({ 'p2:1': 'b', p2: 'd' });
  });

  it('takes revision and copies from the address', () => {
    const choices = startChoices({ rev: 'a', copies: '3' });

    expect(wishOf(choices, null)).toMatchObject({ revision_id: 'a', copies: 3, lines: [] });
    expect(startChoices({ copies: '500' }).copies).toBe(1);
  });

  it('sends an empty or wrong field as unknown, never as 0', () => {
    const choices = { ...startChoices({}), typed: { 'p1:1': { grams: '', notUsed: false } } };
    const wrong = { ...startChoices({}), typed: { 'p1:1': { grams: '0', notUsed: false } } };

    expect(wishOf(choices, null).lines?.[0]).toMatchObject({ is_typed: true, grams: null });
    expect(wishOf(wrong, null).lines?.[0]).toMatchObject({ grams: null });
    expect(hasMistake(wrong)).toBe(true);
  });

  it('names the lines of a plate without figures, so that spools are offered', () => {
    const lines = wishOf(startChoices({}), answerOf()).lines;

    expect(lines).toEqual([expect.objectContaining({ plate_id: 'p1', channel: 1 })]);
  });

  it('asks nothing when back to what it was, and names what changed', () => {
    const started = startChoices({});

    expect(closingSentence(started, started, NAMES)).toBeNull();
    expect(closingSentence({ ...started, copies: 2 }, started, NAMES)).toBe(
      'Your choice of 2 copies isn’t in your plan yet.',
    );
    expect(
      closingSentence(
        {
          ...started,
          typed: { 'p1:1': { grams: '12,7', notUsed: false } },
          times: { p1: { hours: '', minutes: '52' } },
        },
        started,
        NAMES,
      ),
    ).toBe('12.70 g and 52 min for revision b aren’t saved.');
  });

  it('names the other colour in the closing question', () => {
    const started = startChoices({});
    const chosen = { ...started, approved: { 'p1:1': 'PETG/White' } };

    expect(closingSentence(chosen, started, { ...NAMES, swap: 'white instead of black' })).toBe(
      'White instead of black isn’t in your plan yet.',
    );
  });
});
