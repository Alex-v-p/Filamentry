import { onSpoolText, reservedText, scaleText } from './amount-text';
import { amount, weighing } from './test-amounts';

describe('On the spool (list and slot card)', () => {
  it.each([
    ['estimated', '29.52', 'About 30 g'],
    ['rough', '500.00', 'About 500 g'],
    ['at_most', '192.00', 'At most 192 g'],
    ['probably_empty', '-2.00', 'Probably empty'],
    ['measured', '0.00', '0 g'],
    ['measured', '0.40', 'Less than 1 g'],
  ] as const)('writes a %s amount of %s', (certainty, net, expected) => {
    expect(onSpoolText(amount({ certainty, net_g: net }))).toBe(expected);
  });

  it('never writes an unknown amount as grams', () => {
    expect(onSpoolText(amount({ certainty: 'unknown', net_g: null }))).toBe('Unknown');
  });

  it('adds "About" to an old reading only when estimates came off since', () => {
    const old = amount({ certainty: 'old_reading' });

    expect(onSpoolText(old)).toBe('192 g');
    expect(onSpoolText({ ...old, estimated_since_g: '12.70' })).toBe('About 192 g');
  });

  it('shows the scale weight only while the number is exactly that weighing', () => {
    expect(scaleText(amount(), weighing())).toBe('392 less 200 empty');
    expect(scaleText(amount(), weighing({ is_whole_story: false }))).toBeNull();
  });
});

describe('Reserved', () => {
  it('says "None", or the grams rounded up with the number of plates', () => {
    expect(reservedText(amount(), 0)).toBe('None');
    expect(reservedText(amount({ reserved_g: '26.30' }), 1)).toBe('27 g');
    expect(reservedText(amount({ reserved_g: '174' }), 2)).toBe('174 g for 2 plates');
  });
});
