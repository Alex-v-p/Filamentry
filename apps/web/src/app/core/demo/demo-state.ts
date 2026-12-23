import { Injectable, Signal, signal } from '@angular/core';

/** Which text the demo strip shows. */
export type DemoStrip = 'demo' | 'demo-marked' | 'own-printer' | 'off';

/** What the server says about sample data and the printer source. Nothing is known yet. */
@Injectable({ providedIn: 'root' })
export class DemoState {
  /** Null shows no strip from here. */
  readonly strip: Signal<DemoStrip | null> = signal(null);

  /** Whether demo items carry the "Demo" mark. */
  readonly showsMarks: Signal<boolean> = signal(false);

  /** Whether demo items show full dates with the year, never "today" or an age. */
  readonly usesFullDates: Signal<boolean> = signal(false);
}
