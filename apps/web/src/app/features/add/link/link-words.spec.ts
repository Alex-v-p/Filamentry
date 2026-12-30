import { linkMistake, nameFromLink, normaliseLink } from './link-words';

describe('saving a link', () => {
  it('adds https to an address typed without it', () => {
    expect(normaliseLink(' example.invalid/guard ')).toBe('https://example.invalid/guard');
    expect(normaliseLink('http://example.invalid/')).toBe('http://example.invalid/');
    expect(normaliseLink('not a link')).toBe('not a link');
  });

  it('refuses what isn’t a web address', () => {
    expect(linkMistake('https://example.invalid/guard')).toBeNull();
    expect(linkMistake('')).not.toBeNull();
    expect(linkMistake('not a link')).not.toBeNull();
    expect(linkMistake('ftp://example.invalid/a')).not.toBeNull();
    expect(linkMistake(`https://example.invalid/${'a'.repeat(2000)}`)).not.toBeNull();
  });

  it('takes a name from the last words of the address', () => {
    expect(nameFromLink('https://example.invalid/models/headset-stand/?a=1')).toBe('Headset stand');
    expect(nameFromLink('https://example.invalid/')).toBe('example.invalid');
  });
});
