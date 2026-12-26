/**
 * Reads what every model needs, so that "Filament needed" and "Estimate" still work when
 * Filamentry can't be reached later.
 */
import { DestroyRef, Injectable, inject } from '@angular/core';
import { Subscription, forkJoin, switchMap, timer } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { SessionCache } from '../../../core/data/session-cache';
import { DeviceCopy } from './device-copy';
import { ANY_FILAMENT, EstimateChoice, withGrams } from './kept-facts';

/** After the list and its tiles, which someone is waiting for. */
export const FIGURES_AFTER_MS = 2_000;

/** A limit above every plate, so that every model with grams is listed. */
const EVERY_PLATE = '10000';

const CHOICES: readonly EstimateChoice[] = ['slicer', 'entered', 'none'];

@Injectable({ providedIn: 'root' })
export class DeviceFigures {
  private readonly api = inject(ApiClient);

  private readonly deviceCopy = inject(DeviceCopy);

  private reading: Subscription | null = null;

  constructor() {
    // A read that was sent before signing out must not fill the emptied device again.
    const stop = () => this.reading?.unsubscribe();
    const unregister = inject(SessionCache).register(stop);

    inject(DestroyRef).onDestroy(() => {
      stop();
      unregister();
    });
  }

  /** Replaces a read that didn't finish. A failed one leaves what was kept. */
  read(): void {
    this.reading?.unsubscribe();
    this.reading = timer(FIGURES_AFTER_MS)
      .pipe(switchMap(() => forkJoin([this.ask([]), ...CHOICES.map((one) => this.ask([one]))])))
      .subscribe({
        next: ([everything, ...perChoice]) => {
          const estimates = Object.fromEntries(
            CHOICES.map((choice, index) => {
              const { matches, no_estimate, material_unknown } = perChoice[index];
              const rows = [...matches, ...no_estimate, ...material_unknown];

              return [choice, rows.map((row) => row.model.id)];
            }),
          );

          this.deviceCopy.keepFacts((facts) => ({
            ...withGrams(facts, ANY_FILAMENT, everything, EVERY_PLATE, true),
            estimates,
          }));
        },
        error: () => undefined,
      });
  }

  private ask(estimates: EstimateChoice[]) {
    return this.api.get('/api/v1/catalogue/grams', {
      query: { max_grams: EVERY_PLATE, estimates },
    });
  }
}
