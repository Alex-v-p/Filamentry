import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

import { ApiClient } from '../api/api-client';
import type { components } from '../api/generated/api';

/**
 * What the server knows about one key. `closed`: nothing was saved, and nothing will be. `result`
 * is the stored answer of a save that was done; it can be empty or only an ID.
 */
export type SaveOutcome = components['schemas']['SaveOutcome'];

/** Asks what became of a save by its key. */
@Injectable({ providedIn: 'root' })
export class SaveOutcomes {
  private readonly api = inject(ApiClient);

  read(key: string): Observable<SaveOutcome> {
    return this.api.post('/api/v1/system/saves/{key}/outcome', { path: { key } });
  }
}
