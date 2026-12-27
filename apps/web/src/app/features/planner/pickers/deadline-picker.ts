import { Component, input, output } from '@angular/core';

export interface Deadline {
  at: string;
  whenLate: 'tell' | 'plan_anyway';
}

/** The deadline of a project (board K54.6). Saves nothing. Draws nothing yet (PL9). */
@Component({
  selector: 'app-deadline-picker',
  template: '',
})
export class DeadlinePicker {
  /** Null: no deadline. */
  readonly value = input.required<Deadline | null>();

  readonly chosen = output<Deadline | null>();

  readonly cancelled = output<void>();
}
