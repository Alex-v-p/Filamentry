import { Injectable, inject } from '@angular/core';
import { Observable, catchError, exhaustMap, of, takeWhile, throwError, timer } from 'rxjs';

import { ApiClient } from '../api/api-client';
import type { components } from '../api/generated/api';

type Run = { status: components['schemas']['RunStatus'] };

export function pendingRun(run: Run): boolean {
  return run.status === 'queued' || run.status === 'running';
}

/** A missed read leaves the run alone. Don't overlap slow reads or skip the final result. */
export function followRun<T extends Run>(
  read: () => Observable<T>,
  delay = 0,
  retry: (error: unknown) => boolean = () => true,
) {
  return timer(delay, 1000).pipe(
    exhaustMap(() =>
      read().pipe(
        catchError((error: unknown) => (retry(error) ? of(null) : throwError(() => error))),
      ),
    ),
    takeWhile((run) => !run || pendingRun(run), true),
  );
}

@Injectable({ providedIn: 'root' })
export class RunFollow {
  private readonly api = inject(ApiClient);

  details(runId: string) {
    return followRun(() =>
      this.api.get('/api/v1/ai/runs/{run_id}/details', { path: { run_id: runId } }),
    );
  }
}
