/**
 * The three things the owner can do about watching: pause it, watch again and try once now. All of
 * them change only what the app does; nothing is sent to the printer.
 */
import { Injectable, inject } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions } from '../../../core/saves/save-actions';

export type PauseLength = components['schemas']['PauseLength'];

@Injectable({ providedIn: 'root' })
export class Monitoring {
  private readonly api = inject(ApiClient);

  private readonly actions = inject(SaveActions);

  pause(printerId: string, length: PauseLength, done: () => void): Promise<unknown> {
    return this.actions.run({
      doing: 'pausing the monitoring',
      notDone: 'The monitoring isn’t paused.',
      send: (idempotencyKey) =>
        this.api.put('/api/v1/printer/printers/{printer_id}/monitoring', {
          path: { printer_id: printerId },
          body: { paused: true, length },
          idempotencyKey,
        }),
      done: () => done(),
    });
  }

  watchAgain(printerId: string, done: () => void): Promise<unknown> {
    return this.actions.run({
      doing: 'watching again',
      notDone: 'Filamentry isn’t watching again yet.',
      send: (idempotencyKey) =>
        this.api.put('/api/v1/printer/printers/{printer_id}/monitoring', {
          path: { printer_id: printerId },
          body: { paused: false },
          idempotencyKey,
        }),
      done: () => done(),
    });
  }

  lookNow(printerId: string, done: () => void): Promise<unknown> {
    return this.actions.run({
      doing: 'trying the printer now',
      notDone: 'Filamentry didn’t try the printer.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/printer/printers/{printer_id}/look-now', {
          path: { printer_id: printerId },
          idempotencyKey,
        }),
      done: () => done(),
    });
  }
}
