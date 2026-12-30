import { EMPTY_SPOOL_WEIGHT, SCALE_WEIGHT, readGrams } from './grams-entry';

describe('readGrams', () => {
  it.each([
    ['356', '356'],
    [' 356 g ', '356'],
    ['12.5 grams', '12.5'],
    ['12,5', '12.5'],
    ['12.75', '12.75'],
    ['1,214', '1214'],
    ['1,214.5', '1214.5'],
    ['007', '7'],
    ['0', '0'],
  ])('reads %s as %s', (text, value) => {
    expect(readGrams(text, SCALE_WEIGHT)).toEqual({ value, problem: null });
  });

  it.each([
    ['', 'Enter the weight on the scale.'],
    ['35o', 'Use a number, like 356.'],
    ['g', 'Use a number, like 356.'],
    ['-3', 'Use a number, like 356.'],
    ['1.214', 'Use at most two decimals.'],
    ['1.234', 'Use at most two decimals.'],
    ['1.230', 'Use at most two decimals.'],
    ['0,125', 'Use at most two decimals.'],
    ['10,000', 'Enter at most 9,999 g.'],
  ])('refuses "%s"', (text, problem) => {
    expect(readGrams(text, SCALE_WEIGHT)).toEqual({ value: null, problem });
  });

  it('leaves an empty weight of the spool open, and limits it', () => {
    expect(readGrams('', EMPTY_SPOOL_WEIGHT)).toEqual({ value: null, problem: null });
    expect(readGrams('2001', EMPTY_SPOOL_WEIGHT).problem).toBe('Enter 0 to 2,000 g.');
  });
});
