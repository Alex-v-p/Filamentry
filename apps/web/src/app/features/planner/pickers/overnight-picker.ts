import { Component, input, output } from '@angular/core';

export type Overnight = 'rules' | 'always' | 'never';

/** Overnight per plate (boards K26.26 and K26.27). Saves nothing. Draws nothing yet (PL9). */
@Component({
  selector: 'app-overnight-picker',
  template: '',
})
export class OvernightPicker {
  readonly value = input.required<Overnight>();

  /** Why "Never" can't be chosen; null when it can. */
  readonly neverReason = input<string | null>(null);

  readonly chosen = output<Overnight>();

  readonly cancelled = output<void>();
}
