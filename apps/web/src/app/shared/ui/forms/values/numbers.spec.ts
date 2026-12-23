import { durationText, parseDuration } from './duration-text';
import { gramsText, parseGrams, sameGrams } from './grams-text';
import { parseWholeNumber } from './whole-number-text';

describe('parseGrams', () => {
  it.each([
    ['359', '359.00'],
    ['1,5', '1.50'],
    ['1.5', '1.50'],
    ['12,75', '12.75'],
    ['1,214', '1214.00'],
    ['1.214', '1214.00'],
    ['1,214.5', '1214.50'],
    ['1.214,50', '1214.50'],
    ['1 214', '1214.00'],
    ['0.500', '0.50'],
    ['0', '0.00'],
    ['007', '7.00'],
    ['359 g', '359.00'],
    [' 12,7g ', '12.70'],
    ['99,999', '99999.00'],
  ])('reads %s as %s', (text, value) => {
    expect(parseGrams(text)).toEqual({ value, problem: null });
  });

  it.each([
    '0.125', // Not thousands after a leading 0, and too exact for grams.
    '12.3456',
    '1234,567',
    '1,214,5',
    '1.21.4',
    '100000',
    '99,999.01',
    '-5',
    'g',
    '1.2 kg',
    'abc',
    '5.',
  ])('refuses %s', (text) => {
    expect(parseGrams(text)).toEqual({ value: null, problem: expect.any(String) });
  });

  it('keeps an empty field unknown', () => {
    expect(parseGrams('  ')).toEqual({ value: null, problem: null });
    expect(gramsText(null)).toBe('');
  });

  it('writes the normal form without losing a decimal of the server', () => {
    expect(gramsText('1214.000')).toBe('1,214');
    expect(gramsText('1081.47')).toBe('1,081.47');
    expect(gramsText('1.50')).toBe('1.50');
    expect(gramsText('12.345')).toBe('12.345');
  });

  it('compares amounts, not texts', () => {
    expect(sameGrams('359.000', '359.00')).toBe(true);
    expect(sameGrams(null, '0.00')).toBe(false);
  });
});

describe('parseWholeNumber', () => {
  it('accepts its own unit and nothing else behind the number', () => {
    expect(parseWholeNumber('15 min', 'min').value).toBe(15);
    expect(parseWholeNumber('', 'min')).toEqual({ value: null, problem: null });
    expect(parseWholeNumber('1.5').problem).not.toBeNull();
    expect(parseWholeNumber('15 h', 'min').problem).not.toBeNull();
  });
});

describe('parseDuration', () => {
  it('carries more than 59 minutes into the hours', () => {
    const { value } = parseDuration({ hours: '', minutes: '90' });

    expect(value).toBe(5400);
    expect(durationText(value)).toEqual({ hours: '1', minutes: '30' });
  });

  it('counts one empty part as 0 and two as unknown', () => {
    expect(parseDuration({ hours: '2', minutes: '' }).value).toBe(7200);
    expect(parseDuration({ hours: '', minutes: '' })).toEqual({ value: null, problem: null });
    expect(durationText(null)).toEqual({ hours: '', minutes: '' });
  });

  it.each([
    ['0', '0'],
    ['0', ''],
    ['1000', '0'],
    ['999', '60'],
    ['1.5', ''],
    ['-1', '0'],
  ])('refuses %s h %s min', (hours, minutes) => {
    expect(parseDuration({ hours, minutes }).problem).not.toBeNull();
  });
});
