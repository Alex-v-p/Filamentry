import { Component, input, output } from '@angular/core';

/** Copies of a plate, 1 to 99 (board K26.28). Saves nothing. Draws nothing yet (PL9). */
@Component({
  selector: 'app-copies-picker',
  template: '',
})
export class CopiesPicker {
  readonly value = input.required<number>();

  /** What is printed or printing: copies can't go below it. */
  readonly least = input(1);

  readonly chosen = output<number>();

  readonly cancelled = output<void>();
}
