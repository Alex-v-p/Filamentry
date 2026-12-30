import { Injectable, inject } from '@angular/core';
import { of } from 'rxjs';

import { TypedApi } from '../../../core/api/api-client';
import type { QuickResult } from '../../../core/api/quick-contracts';
import { SaveActions } from '../../../core/saves/save-actions';
import type { WeighResult } from '../data/filament-types';
import { SpoolChanges } from '../forms/spool-changes';
import { exactGrams } from '../text/amount-text';

interface ApplyReading {
  attempt_id: string;
  version: number;
  basis: string;
}

interface Applied extends QuickResult {
  event_id: string;
  used_g: string;
}

const APPLY = '/api/v1/filament/weigh-ins/{weigh_in_id}/apply';

// The foundation client still describes the 501 stub. Use the same HTTP and problem handling.
interface ApplyPaths {
  [APPLY]: {
    post: {
      parameters: { path: { weigh_in_id: string }; header: { 'Idempotency-Key': string } };
      requestBody: { content: { 'application/json': ApplyReading } };
      responses: { 200: { content: { 'application/json': Applied } } };
    };
  };
}

export function usageOffer(result: WeighResult) {
  const measured = result.measures;
  if (
    result.not_counted ||
    !measured?.attempt_id ||
    measured.used_g == null ||
    measured.version == null ||
    !measured.basis ||
    measured.reason
  ) {
    return null;
  }

  return {
    result,
    name: measured.name || 'this print',
    grams: exactGrams(measured.used_g),
    body: {
      attempt_id: measured.attempt_id,
      version: measured.version,
      basis: measured.basis,
    },
  };
}

export type UsageOffer = NonNullable<ReturnType<typeof usageOffer>>;

@Injectable({ providedIn: 'root' })
export class ApplyMeasurement {
  private readonly api = new TypedApi<ApplyPaths>();
  private readonly saves = inject(SaveActions);
  private readonly changes = inject(SpoolChanges);

  use({ result, name, body }: UsageOffer) {
    return this.saves.run<Applied>({
      doing: `saving filament used by ${name}`,
      notDone: 'The weight is saved. Couldn’t use it for the print.',
      send: (idempotencyKey) =>
        this.api.post(APPLY, {
          path: { weigh_in_id: result.weigh_in_id },
          body,
          idempotencyKey,
        }),
      readStored: (stored) => of(stored as unknown as Applied),
      done: (saved) => {
        this.changes.changed();
        const text = saved ? `${name} · ${exactGrams(saved.used_g)} used` : 'Filament use saved';
        return {
          text,
          undo: saved?.event_id ? this.changes.undo(saved.event_id, text) : undefined,
        };
      },
    });
  }
}
