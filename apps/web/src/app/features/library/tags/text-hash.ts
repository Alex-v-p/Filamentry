/** A short stand-in for a long list of ids, to name one form in the browser's storage. */
export function hashOf(ids: readonly string[]): string {
  let hash = 0;

  for (const character of [...ids].sort().join()) {
    hash = (Math.imul(hash, 31) + character.charCodeAt(0)) | 0;
  }

  return `${ids.length}-${(hash >>> 0).toString(36)}`;
}
