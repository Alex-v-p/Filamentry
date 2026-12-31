import { SchemaPath, validate } from '@angular/forms/signals';

import { countText } from './whole-number-text';

export const MAX_NAME_LENGTH = 120;
export const MAX_NOTES_LENGTH = 4000;

/** Characters as the server counts them: an emoji is one, not two. */
export function textLength(text: string): number {
  return [...text].length;
}

/** "4,012 of 4,000 characters. Remove 12." */
export function lengthProblem(text: string, most: number): string | null {
  const length = textLength(text);

  return length <= most
    ? null
    : `${countText(length)} of ${countText(most)} characters. Remove ${countText(length - most)}.`;
}

/** Required, 1 to 120 characters without the spaces around them. */
export function nameRule(path: SchemaPath<string>, missing: string, most = MAX_NAME_LENGTH): void {
  validate(path, ({ value }) => {
    const name = value().trim();
    const message = name === '' ? missing : lengthProblem(name, most);

    return message ? { kind: 'name', message } : null;
  });
}

/** Optional text with a limit. Typing more is allowed, saving isn't. */
export function lengthRule(path: SchemaPath<string>, most = MAX_NOTES_LENGTH): void {
  validate(path, ({ value }) => {
    const message = lengthProblem(value(), most);

    return message ? { kind: 'length', message } : null;
  });
}

/** For a value that is `null` until it is entered or chosen: "Enter the weight.". */
export function requiredRule<Value>(path: SchemaPath<Value | null>, missing: string): void {
  validate(path, ({ value }) => (value() === null ? { kind: 'required', message: missing } : null));
}
