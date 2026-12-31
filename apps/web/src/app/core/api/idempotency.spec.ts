import { RequestKey, survivesJson } from './idempotency';

describe('RequestKey', () => {
  it('keeps the key for the same request, whatever the order of the fields', () => {
    const key = new RequestKey();

    expect(key.keyFor({ grams: '44', spool: 'B' })).toBe(key.keyFor({ spool: 'B', grams: '44' }));
  });

  it('makes a new key for other values, and after the result is known', () => {
    const key = new RequestKey();
    const first = key.keyFor({ grams: '44' });
    const changed = key.keyFor({ grams: '45' });

    expect(changed).not.toBe(first);

    key.reset();
    expect(key.keyFor({ grams: '45' })).not.toBe(changed);
  });

  it('goes on with a restored key, but not for other values', () => {
    const key = new RequestKey();

    key.restore('key-from-before', { grams: '44' });
    expect(key.keyFor({ grams: '44' })).toBe('key-from-before');
    expect(key.keyFor({ grams: '45' })).not.toBe('key-from-before');
  });

  it('tells uploads apart by their files', () => {
    const upload = (name: string, content: string) => {
      const form = new FormData();

      form.append('file', new File([content], name, { lastModified: 1 }));
      return form;
    };
    const key = new RequestKey();
    const first = key.keyFor(upload('a.stl', 'solid'));

    expect(key.keyFor(upload('a.stl', 'solid'))).toBe(first);
    expect(key.keyFor(upload('b.stl', 'solid'))).not.toBe(first);
    expect(() => key.keyFor(new Blob(['x']))).toThrow(TypeError);
  });

  it('knows that a file does not survive being kept as text', () => {
    expect(survivesJson({ name: 'Black E', notes: undefined })).toBe(true);
    expect(survivesJson({ picture: new File(['x'], 'a.png') })).toBe(false);
  });
});
