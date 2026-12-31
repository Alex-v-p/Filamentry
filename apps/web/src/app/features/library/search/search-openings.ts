/**
 * Tells the server which search led to a model, for "Recent searches" and "Find it faster next
 * time?" (board G24.9). Both are conveniences: a failure says nothing.
 */
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, of, switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { randomId } from '../../../core/api/random-id';

@Injectable({ providedIn: 'root' })
export class SearchOpenings {
  private readonly api = inject(ApiClient);

  searched(words: string): void {
    this.record(words).subscribe();
  }

  /** A model opened from the results of these words. */
  opened(modelId: string, words: string): void {
    this.open(modelId, words).subscribe();
  }

  /** A model chosen from the suggestions: the search counts as made, then as leading there. */
  chose(modelId: string, words: string): void {
    this.record(words)
      .pipe(switchMap(() => this.open(modelId, words)))
      .subscribe();
  }

  private record(words: string): Observable<unknown> {
    return this.api
      .post('/api/v1/library/recent-searches', {
        body: { text: words },
        idempotencyKey: randomId(),
      })
      .pipe(catchError(() => of(null)));
  }

  private open(modelId: string, words: string): Observable<unknown> {
    return this.api
      .post('/api/v1/library/models/{model_id}/opened', {
        path: { model_id: modelId },
        body: { search_text: words },
      })
      .pipe(catchError(() => of(null)));
  }
}
