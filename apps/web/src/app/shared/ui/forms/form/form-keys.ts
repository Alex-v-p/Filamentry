import { randomId } from '../../../../core/api/random-id';

/** What makes the next keys of a form, as text. */
export interface KeptKeys {
  root: string;

  /** The keys that ended without a save. They can't save anything any more. */
  ended: readonly string[];
}

/**
 * The `Idempotency-Key`s of one form. A key is made from the form and from what it sends, so a copy
 * of the browser tab with the same values sends the same key, and the server stores one thing. With
 * other values the key is another one: "done" about a key is always about the values sent with it.
 */
export class FormKeys {
  private root = randomId();

  private ended: readonly string[] = [];

  /**
   * The same request gets the same key until that key ended. Null is a request that can't be told
   * apart from another one, such as with a password, and always gets a new key.
   */
  keyFor(request: unknown | null): string {
    const text = request === null ? null : textOf(request);

    if (text === null) {
      return randomId();
    }

    const key = `${this.root}.${hashOf(text)}`;
    let next = key;

    for (let count = 2; this.ended.includes(next); count++) {
      next = `${key}.${count}`;
    }

    return next;
  }

  end(key: string): void {
    this.ended = [...this.ended, key];
  }

  /** What comes now is another thing, also with the same values. */
  startOver(): void {
    this.root = randomId();
    this.ended = [];
  }

  keep(): KeptKeys {
    return { root: this.root, ended: this.ended };
  }

  goOnWith({ root, ended }: KeptKeys): void {
    this.root = root;
    this.ended = ended;
  }
}

/** The order in which a form was filled makes no difference. Null when something has no text. */
function textOf(request: unknown): string | null {
  let isWhole = true;

  const text = JSON.stringify(request, (_, part: unknown) => {
    if (part === null || typeof part !== 'object' || Array.isArray(part)) {
      return part;
    }

    // The bytes can't be read at once; these tell the files an owner picks apart.
    if (part instanceof File) {
      return { file: [part.name, part.size, part.type, part.lastModified] };
    }

    if (Object.getPrototypeOf(part) !== Object.prototype) {
      isWhole = false;
    }

    return Object.fromEntries(
      Object.entries(part).sort(([first], [second]) => (first < second ? -1 : 1)),
    );
  });

  return isWhole ? text : null;
}

/**
 * Tells values of one form apart; it protects nothing. `crypto.subtle` can't be used, because it
 * only exists on HTTPS.
 */
function hashOf(text: string): string {
  return [1, 2].map((seed) => mixed(text, seed)).join('');
}

/** 53 bits, by the public "cyrb53". */
function mixed(text: string, seed: number): string {
  let high = 0xdeadbeef ^ seed;
  let low = 0x41c6ce57 ^ seed;

  for (let index = 0; index < text.length; index++) {
    const code = text.charCodeAt(index);

    high = Math.imul(high ^ code, 2654435761);
    low = Math.imul(low ^ code, 1597334677);
  }

  high = Math.imul(high ^ (high >>> 16), 2246822507) ^ Math.imul(low ^ (low >>> 13), 3266489909);
  low = Math.imul(low ^ (low >>> 16), 2246822507) ^ Math.imul(high ^ (high >>> 13), 3266489909);

  return (4294967296 * (2097151 & low) + (high >>> 0)).toString(36);
}
