import { activityFilterSpec } from './activity-address';

describe('the address of the Activity page', () => {
  it.each(['from', 'to'] as const)('reads only real days for “%s”', (name) => {
    const read = (value: string) => activityFilterSpec[name].read([value]);

    expect(read('2026-01-15')).toBe('2026-01-15');
    expect(read('2028-02-29')).toBe('2028-02-29');

    for (const wrong of ['2026-13-45', '2026-02-30', '0000-01-01', '9999-12-31', '15-01-2026']) {
      expect(read(wrong)).toBe('');
    }
  });
});
