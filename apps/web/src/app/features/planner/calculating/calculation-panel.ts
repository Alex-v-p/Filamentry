import { Component, input, output } from '@angular/core';

/** "Looking for the best plan" (boards K36 and K37). Draws nothing yet (PL10). */
@Component({
  selector: 'app-calculation-panel',
  template: '',
})
export class CalculationPanel {
  /** The bar shows time used, not how far the calculation is. */
  readonly secondsUsed = input.required<number>();

  readonly secondsLimit = input.required<number>();

  readonly cancelAsked = output<void>();
}
