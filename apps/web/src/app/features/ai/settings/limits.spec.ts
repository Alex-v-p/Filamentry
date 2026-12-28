import { limitError } from './limits';

describe('AI limits', () => {
  it('refuses 300 seconds with the give-up range from D8 criterion 11', () => {
    expect(limitError('timeout', '300')).toBe('Enter 5 to 240 s.');
  });

  it.each([
    ['waiting', '1', '1000', '1001'],
    ['timeout', '5', '240', '241'],
    ['dropAfter', '1', '168', '169'],
  ] as const)('checks the inclusive whole-number range for %s', (field, least, most, over) => {
    expect(limitError(field, least)).toBeNull();
    expect(limitError(field, most)).toBeNull();
    expect(limitError(field, over)).not.toBeNull();
    expect(limitError(field, '4.5')).not.toBeNull();
    expect(limitError(field, '2e1')).not.toBeNull();
    expect(limitError(field, '')).not.toBeNull();
  });
});
