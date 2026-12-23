import { firstValueFrom, of, throwError } from 'rxjs';

import { UserIntent } from './idempotency';

describe('UserIntent', () => {
  it('keeps the key for a retry, whatever the order of the fields', async () => {
    const intent = new UserIntent();
    const keys: string[] = [];
    const fail = (key: string) => {
      keys.push(key);
      return throwError(() => new Error('lost'));
    };

    await expect(firstValueFrom(intent.run({ grams: '44', spool: 'B' }, fail))).rejects.toThrow();
    await expect(firstValueFrom(intent.run({ spool: 'B', grams: '44' }, fail))).rejects.toThrow();

    expect(keys[0]).toBe(keys[1]);
  });

  it('makes a new key when the request changes or after success', async () => {
    const intent = new UserIntent();
    const first = intent.keyFor({ grams: '44' });
    const changed = intent.keyFor({ grams: '45' });

    expect(changed).not.toBe(first);

    await firstValueFrom(intent.run({ grams: '45' }, (key) => of(key)));

    expect(intent.keyFor({ grams: '45' })).not.toBe(changed);
  });
});
