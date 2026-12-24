import { Injectable } from '@angular/core';

import type { ObstacleOut, SpoolRef } from '../data/filament-types';

/** Why a spool can't be marked as used up now (H14, H15.12, H18.10). */
export function usedUpReason(_obstacle: ObstacleOut): string {
  return '';
}

/**
 * "Mark as used up" and "Use again", with their toasts, Undo and the question for a taken name.
 * Each resolves to true once saved, so the caller knows to read again.
 */
@Injectable({ providedIn: 'root' })
export class UsedUp {
  /** One request for all of them, all or nothing. */
  mark(_spools: readonly SpoolRef[]): Promise<boolean> {
    return Promise.resolve(false);
  }

  useAgain(_spool: SpoolRef): Promise<boolean> {
    return Promise.resolve(false);
  }
}
