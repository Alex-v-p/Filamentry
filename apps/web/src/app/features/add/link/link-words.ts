/** The rules of "Behaviour: links" that the form needs before saving. */

/** Adds "https://" to a typed name with a dot and no spaces. The address is never opened. */
export function normaliseLink(typed: string): string {
  const text = typed.trim();

  if (!text || /^[a-z][a-z0-9+.-]*:\/\//i.test(text)) {
    return text;
  }

  return text.includes('.') && !/\s/.test(text) ? `https://${text}` : text;
}

/** Null when it can be saved. */
export function linkMistake(link: string): string | null {
  if (!link) {
    return 'Paste the web address first.';
  }

  if (link.length > 2000) {
    return 'This address is too long to save.';
  }

  try {
    const url = new URL(link);

    if (
      /^https?:\/\//i.test(link) &&
      !/\s|\\/.test(link) &&
      !url.username &&
      !url.password &&
      url.hostname
    ) {
      return null;
    }
  } catch {
    // The field uses the same repair message for incomplete and malformed addresses.
  }

  return 'Paste a web address, for example https://example.com/model.';
}

/** “.../models/headset-stand” gives “Headset stand”. */
export function nameFromLink(link: string): string {
  if (linkMistake(link)) {
    return '';
  }

  const url = new URL(link);
  const last = url.pathname.split('/').filter(Boolean).at(-1) ?? '';
  let slug = last;

  try {
    slug = decodeURIComponent(last);
  } catch {
    // The server can keep a literal percent in a link.
  }

  const words = slug
    .replace(/\.[a-z0-9]{2,4}$/i, '')
    .replace(/[-_+]+/g, ' ')
    .replace(/[\p{Cc}\p{Cf}]/gu, '')
    .trim();

  return words ? words[0].toUpperCase() + words.slice(1, 120) : url.hostname;
}
