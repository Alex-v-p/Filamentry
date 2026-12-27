import { Injectable, computed, inject, signal } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { Clock } from '../../../core/format/clock';
import { ServerClock } from '../../../core/format/server-clock';

/**
 * The time that plans are made and shown by (D5, "One clock per source"): with the recorded demo
 * it is the recording's. Until the planner has said it, the server's time stands in.
 */
@Injectable({ providedIn: 'root' })
export class PlannerClock {
  private readonly api = inject(ApiClient);

  private readonly clock = inject(Clock);

  private readonly serverClock = inject(ServerClock);

  private readonly offsetMs = signal<number | null>(null);

  readonly now = computed(
    () => this.clock.now() + (this.offsetMs() ?? this.serverClock.offsetMs()),
  );

  ask(): void {
    this.api.get('/api/v1/planner/page').subscribe({
      next: (page) => this.observe(page.now),
      // Without an answer the server's time goes on standing in.
      error: () => undefined,
    });
  }

  /** `PageView.now` of an answer that has just arrived. */
  observe(plannerNow: string): void {
    const plannerMs = Date.parse(plannerNow);

    if (!Number.isNaN(plannerMs)) {
      this.offsetMs.set(plannerMs - this.clock.now());
    }
  }
}
