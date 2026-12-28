import { of, throwError } from 'rxjs';

import type { components } from '../api/generated/api';
import { followRun } from './run-follow';

type Status = components['schemas']['RunStatus'];

describe('following a run', () => {
  afterEach(() => vi.useRealTimers());

  it('tries again after a missed read and stops after the finished result', async () => {
    vi.useFakeTimers();

    const read = vi
      .fn()
      .mockReturnValueOnce(of({ status: 'queued' as Status }))
      .mockReturnValueOnce(throwError(() => new Error('server missed a read')))
      .mockReturnValueOnce(of({ status: 'succeeded' as Status }));
    const received = vi.fn();

    followRun<{ status: Status }>(read).subscribe(received);
    await vi.advanceTimersByTimeAsync(5000);

    expect(read).toHaveBeenCalledTimes(3);
    expect(received.mock.calls).toEqual([
      [{ status: 'queued' }],
      [null],
      [{ status: 'succeeded' }],
    ]);
  });
});
