/** A change that is sent again with the same key when the owner tries again, so it happens once. */
import { signal } from '@angular/core';
import { Observable, firstValueFrom } from 'rxjs';

import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';

export class BuildRequest {
  private readonly key = new RequestKey();

  readonly busy = signal(false);

  /** What the server said, or that nothing came back. */
  readonly problem = signal('');

  /** Null: it didn't happen, or nobody knows yet; `problem` says which. */
  async send<Result>(
    body: unknown,
    request: (key: string) => Observable<Result>,
  ): Promise<Result | null> {
    if (this.busy()) {
      return null;
    }

    this.busy.set(true);
    this.problem.set('');

    try {
      const result = await firstValueFrom(request(this.key.keyFor(body)));

      this.key.reset();

      return result;
    } catch (error: unknown) {
      this.problem.set(ApiProblem.from(error).detail);

      return null;
    } finally {
      this.busy.set(false);
    }
  }
}
