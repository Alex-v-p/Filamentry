import { areSamePassword, newPasswordMistake, passwordLength } from './password-rules';

describe('password rules', () => {
  it('counts codepoints after normalising', () => {
    // "é" as two codepoints is one after NFC; a family emoji stays five.
    expect(passwordLength('é'.normalize('NFD'))).toBe(1);
    expect(passwordLength('👨‍👩‍👧')).toBe(5);
    expect(areSamePassword('café'.normalize('NFC'), 'café'.normalize('NFD'))).toBe(true);
  });

  it.each([
    [9, false],
    [10, true],
    [200, true],
    [201, false],
  ])('judges a password of %i characters', (length, isAccepted) => {
    expect(newPasswordMistake('😀'.repeat(length)) === null).toBe(isAccepted);
  });
});
