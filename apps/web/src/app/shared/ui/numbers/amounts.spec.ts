import {
  formatGramsAmount,
  formatGramsDifference,
  formatGramsTotal,
  subtractGrams,
} from './amounts';
import { atMostAmount } from './certainty';
import { formatCount, formatPrintTime } from './units';

describe('formatGramsAmount', () => {
  it('rounds each kind in its own direction', () => {
    expect(formatGramsAmount('191.500', 'onSpool')).toBe('192 g');
    expect(formatGramsAmount('173.001', 'reserved')).toBe('174 g');
    expect(formatGramsAmount('18.999', 'free')).toBe('18 g');
    expect(formatGramsAmount('15.001', 'short')).toBe('16 g short');
    expect(formatGramsAmount('1081.47', 'exact')).toBe('1,081.47 g');
  });

  it('writes free filament below zero as a shortage, never with a minus', () => {
    // 584 g on the spool, 565 g reserved, a plate that needs 35 g.
    const free = subtractGrams('584', '565');

    expect(formatGramsAmount(subtractGrams(free, '35'), 'free')).toBe('16 g short');
    expect(formatGramsAmount('-0.001', 'free')).toBe('1 g short');
  });

  it('keeps unknown apart from zero', () => {
    expect(formatGramsAmount(null)).toBeNull();
    expect(formatGramsAmount('0')).toBe('0 g');
    expect(subtractGrams('584', null)).toBeNull();
  });
});

describe('atMostAmount', () => {
  it('puts no upper limit on a spool that is probably empty', () => {
    expect(atMostAmount('192')).toBe('At most 192 g');
    expect(atMostAmount('-4')).toBe('Probably empty');
    expect(atMostAmount(null)).toBeNull();
  });
});

describe('formatGramsTotal', () => {
  const plates = { one: 'plate', many: 'plates' };

  it('says how much is known and how many parts are not', () => {
    expect(formatGramsTotal(['12.5', null], plates)).toEqual({
      value: 'At least 12.50 g',
      note: '1 of 2 plates unknown',
    });
    expect(formatGramsTotal([null, null], plates).value).toBe('Unknown');
  });
});

describe('formatGramsDifference', () => {
  it('writes a difference in words', () => {
    expect(formatGramsDifference('155', '158')).toBe('3 g less');
    expect(formatGramsDifference('160', '158')).toBe('2 g more');
    expect(formatGramsDifference(null, '158')).toBeNull();
  });
});

describe('durations and counts', () => {
  it('rounds print time up to a minute and never counts in days', () => {
    expect(formatPrintTime(45)).toBe('45 s');
    expect(formatPrintTime(2641)).toBe('45 min');
    expect(formatPrintTime(7200)).toBe('2 h');
    expect(formatPrintTime(275_880)).toBe('76 h 38 min');
    expect(formatPrintTime(null)).toBeNull();
  });

  it('counts with one, many and none', () => {
    const plates = { one: 'plate', many: 'plates' };

    expect([0, 1, 12].map((count) => formatCount(count, plates))).toEqual([
      'None',
      '1 plate',
      '12 plates',
    ]);
  });
});

describe('amounts of passed D0', () => {
  it('calls a spool whose sum ends below zero probably empty', () => {
    expect(formatGramsAmount('-0.4')).toBe('Probably empty');
    expect(formatGramsAmount('-4', 'exact')).toBe('Probably empty');
    expect(formatGramsAmount('-16', 'free')).toBe('16 g short');
  });

  it('writes a used amount as entered', () => {
    expect(formatGramsAmount('12.700', 'used')).toBe('12.7 g');
    expect(formatGramsAmount('1200.00', 'used')).toBe('1,200 g');
  });

  it('rounds a duration to the nearest minute from an hour on', () => {
    expect(formatPrintTime(2 * 3600 + 34 * 60 + 13)).toBe('2 h 34 min');
    expect(formatPrintTime(34 * 60 + 13)).toBe('35 min');
  });
});
