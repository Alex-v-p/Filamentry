import { describe, expect, it } from 'vitest';

import { isWebAddress } from './link-rules';

describe('a stored link', () => {
  it('is only http or https', () => {
    expect(isWebAddress('https://example.com/page')).toBe(true);
    expect(isWebAddress('http://example.com')).toBe(true);
    expect(isWebAddress('javascript:alert(1)')).toBe(false);
    expect(isWebAddress('file:///etc/hosts')).toBe(false);
    expect(isWebAddress('example.com')).toBe(false);
  });
});
