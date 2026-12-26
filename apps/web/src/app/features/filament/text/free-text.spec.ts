import { expectedLeftText, freeText } from './free-text';
import { amount } from './test-amounts';

describe('Free to use (list)', () => {
  it.each([
    ['estimated', '29.52', 'About 29 g'],
    ['at_most', '18.00', 'At most 18 g'],
    ['measured', '19.90', '19 g'],
  ] as const)('writes a %s amount of %s free, rounded down', (certainty, free, expected) => {
    expect(freeText(amount({ certainty, free_g: free })).text).toBe(expected);
  });

  it('writes a shortage rounded up and marks it', () => {
    const short = amount({ free_g: '0', short_g: '11.20' });

    expect(freeText(short)).toEqual({ text: '12 g short', isShort: true });
    expect(freeText({ ...short, short_is_at_least: true }).text).toBe('At least 12 g short');
  });

  it.each([
    ['print_ends', 'Unknown until the print ends'],
    ['print_confirmed', 'Unknown until you confirm the print'],
    ['weighed', 'Unknown until you weigh it'],
  ] as const)('says until when it is unknown: %s', (until, expected) => {
    const unknown = amount({ free_g: null, free_unknown_until: until });

    expect(freeText(unknown)).toEqual({ text: expected, isShort: false });
  });

  it('says "Unknown" for a spool without an amount', () => {
    const unknown = amount({ certainty: 'unknown', net_g: null, free_g: null });

    expect(freeText(unknown).text).toBe('Unknown');
  });
});

describe('Expected left', () => {
  it('is never a minus, and says "About" in a sentence', () => {
    const left = amount({ expected_left_g: '37.32' });

    expect(expectedLeftText(left).text).toBe('37 g');
    expect(expectedLeftText(left, { inRunningText: true }).text).toBe('About 37 g');
    expect(expectedLeftText(amount({ expected_left_g: '-21.20' })).text).toBe('22 g short');
  });

  it('is unknown for a spool that is probably empty', () => {
    expect(expectedLeftText(amount({ certainty: 'probably_empty' })).text).toBe('Unknown');
  });
});
