import { validate, SchemaPath } from '@angular/forms/signals';

export const LINK_MISTAKE =
  'That isn’t a web address. It should look like https://example.com/page.';

const LONGEST_LINK = 2000;

/** Only http and https ever become a link on screen; a stored address is never opened by the app. */
export function isWebAddress(text: string): boolean {
  try {
    const url = new URL(text.trim());

    return (url.protocol === 'http:' || url.protocol === 'https:') && text.length <= LONGEST_LINK;
  } catch {
    return false;
  }
}

export function webAddressRule(path: SchemaPath<string>, isRequired: boolean): void {
  validate(path, ({ value }) => {
    const text = value().trim();
    const isMissing = text === '' && isRequired;

    return isMissing || (text !== '' && !isWebAddress(text))
      ? { kind: 'address', message: LINK_MISTAKE }
      : null;
  });
}
