import { Component, input, output } from '@angular/core';

export interface Place {
  place: number;
  label: string;
  /** Why it can't be chosen, such as "Third rail pair is pinned here"; null when it can. */
  taken: string | null;
}

/** The place to pin a plate to (board K26.18). Saves nothing. Draws nothing yet (PL9). */
@Component({
  selector: 'app-order-picker',
  template: '',
})
export class OrderPicker {
  readonly places = input.required<readonly Place[]>();

  /** Null: not pinned. */
  readonly value = input.required<number | null>();

  readonly chosen = output<number | null>();

  readonly cancelled = output<void>();
}
