/*
 * The password rules of docs/design/D9.md, the same as the server's (auth/passwords.py): normalised
 * to NFC first, then counted in codepoints. So "é" is one character on every device, and an emoji
 * made of several codepoints counts as several.
 */

export const PASSWORD_MIN_LENGTH = 10;

export const PASSWORD_MAX_LENGTH = 200;

/** What is sent, and what two typed passwords are compared as. */
export function normalisedPassword(typed: string): string {
  return typed.normalize('NFC');
}

export function passwordLength(typed: string): number {
  return [...normalisedPassword(typed)].length;
}

/** What is wrong with a new password; null when it can be used. The text never holds the value. */
export function newPasswordMistake(typed: string): string | null {
  const length = passwordLength(typed);

  if (length < PASSWORD_MIN_LENGTH) {
    return `Use at least ${PASSWORD_MIN_LENGTH} characters. This one has ${length}.`;
  }

  if (length > PASSWORD_MAX_LENGTH) {
    return `Use at most ${PASSWORD_MAX_LENGTH} characters. This one has ${length}.`;
  }

  return null;
}

export function areSamePassword(first: string, second: string): boolean {
  return normalisedPassword(first) === normalisedPassword(second);
}
