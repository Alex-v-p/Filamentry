import { longWhen, whenText } from './when-text';

const RECORDING = '2026-01-15T17:16:00Z';
const REAL = '2026-12-28T09:24:00Z';

describe('the moments of a plan', () => {
  it('keeps near days short', () => {
    expect(whenText('2026-01-16T06:15:00Z', RECORDING)).toBe('Fri 07:15');
    expect(whenText('2026-01-22T06:15:00Z', RECORDING)).toBe('Thu 07:15, 22 Jan');
    expect(longWhen('2026-01-19T08:49:00Z', RECORDING)).toBe('Monday at 09:49');
  });

  it('has the full date on the other clock, both ways', () => {
    expect(whenText(REAL, RECORDING)).toBe('Mon 28 Dec 2026, 10:24');
    expect(longWhen(REAL, RECORDING)).toBe('Mon 28 Dec 2026, 10:24');
    expect(whenText(RECORDING, REAL)).toBe('Thu 15 Jan 2026, 18:16');
    expect(longWhen(RECORDING, REAL)).toBe('Thu 15 Jan 2026, 18:16');
  });
});
