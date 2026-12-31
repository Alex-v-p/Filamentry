import { Injectable, Signal, computed, effect, inject, signal, untracked } from '@angular/core';

import { ApiClient } from '../api/api-client';
import type { components } from '../api/generated/api';
import { Polling } from '../data/poller';
import { Connection } from '../shell/connection';

/** Which text the demo strip shows. */
export type DemoStrip = 'demo' | 'demo-marked' | 'own-printer' | 'off';

type Answer = components['schemas']['DemoState'];

/** How often the server is asked while the page is visible: docs/design/D0.md, "Freshness". */
const REFRESH_MS = 30_000;

/** A failed read is tried again sooner: simulated data must never pass for real. */
const RETRY_MS = 10_000;

/** What the server says about sample data and the printer source. */
@Injectable({ providedIn: 'root' })
export class DemoState {
  private readonly answer = signal<Answer | null>(null);

  private readonly poller = signal<{ refresh: () => void } | null>(null);

  /** Null shows no strip: nothing known yet, or no sample data loaded. */
  readonly strip: Signal<DemoStrip | null> = computed(() => {
    const answer = this.answer();

    return answer?.demo_data_loaded ? stripFor(answer) : null;
  });

  /** Whether demo items carry the "Demo" mark. They can stay after the sample data is gone. */
  readonly showsMarks: Signal<boolean> = computed(() => this.answer()?.show_demo_marks ?? false);

  /** Whether demo items show full dates with the year, never "today" or an age. */
  readonly usesFullDates: Signal<boolean> = computed(() => {
    const answer = this.answer();

    // Only the recorded demo gives them a clock of their own to be "today" on.
    return answer !== null && answer.printer_source !== 'demo';
  });

  /** The demo data was just loaded or removed here. */
  refresh(): void {
    untracked(this.poller)?.refresh();
  }

  /**
   * Asks now, every 30 s while visible and after a lost connection, until the caller is destroyed.
   * Call in an injection context.
   */
  watch(): void {
    const api = inject(ApiClient);
    const connection = inject(Connection);
    const poller = inject(Polling).watch('demo-state', {
      load: () => api.get('/api/v1/printer/demo-state'),
      intervalMs: REFRESH_MS,
      onData: (answer) => this.answer.set(answer),
    });

    this.poller.set(poller);

    // The server may have restarted with other data.
    effect(() => {
      if (connection.restored() > 0) {
        untracked(() => poller.refresh());
      }
    });

    effect((onCleanup) => {
      if (poller.problem() === null) {
        return;
      }

      const retry = setTimeout(() => poller.refresh(), RETRY_MS);

      onCleanup(() => clearTimeout(retry));
    });
  }
}

/** The text of docs/design/D0.md, "Shell", that fits the printer source. */
function stripFor(answer: Answer): DemoStrip {
  switch (answer.printer_source) {
    case 'cc2':
      return 'own-printer';
    case 'off':
      return 'off';
    case 'demo':
      return answer.show_demo_marks ? 'demo-marked' : 'demo';
  }
}
