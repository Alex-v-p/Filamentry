import { InjectionToken } from '@angular/core';

import type { DropSummary } from '../../core/api/quick-contracts';

/** The Library can enqueue and show progress while the intake queue owns the transfer. */
export interface HomeUploads {
  add(files: readonly File[]): void;
  summary(): DropSummary | undefined;
}

export const HOME_UPLOADS = new InjectionToken<HomeUploads>('HOME_UPLOADS');
