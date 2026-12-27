import { Component, input, output } from '@angular/core';

/** Which plates wait for the fit check of this one (board K26.14). Saves nothing. Draws nothing yet (PL9). */
@Component({
  selector: 'app-fit-check-picker',
  template: '',
})
export class FitCheckPicker {
  readonly plates = input.required<readonly { runId: string; name: string }[]>();

  readonly waiting = input.required<readonly string[]>();

  readonly chosen = output<string[]>();

  readonly cancelled = output<void>();
}
