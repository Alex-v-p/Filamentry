import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, throwError } from 'rxjs';

import { fillPath } from '../api/api-client';
import { ApiProblem } from '../api/problem';

/** What the server knows about one key. `closed`: nothing was saved, and nothing will be. */
export interface SaveOutcome {
  state: 'done' | 'refused' | 'working' | 'closed';

  /** The stored answer of a save that was done. It can be empty or only an ID. */
  result?: Record<string, unknown> | null;

  /** Why it was refused, in the API's error format. */
  problem?: unknown;
}

const OUTCOME_URL = '/api/v1/system/saves/{key}/outcome';

/**
 * Asks what became of a save by its key. A stopgap: the generated client doesn't have this route
 * yet. Then this becomes one call of `ApiClient`.
 */
@Injectable({ providedIn: 'root' })
export class SaveOutcomes {
  private readonly http = inject(HttpClient);

  read(key: string): Observable<SaveOutcome> {
    return this.http
      .post<SaveOutcome>(fillPath(OUTCOME_URL, { key }), null)
      .pipe(catchError((error: unknown) => throwError(() => ApiProblem.from(error))));
  }
}
