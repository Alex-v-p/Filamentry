import { Component, input, output } from '@angular/core';

export type FilamentRule =
  | { kind: 'any' }
  | { kind: 'same'; brand: boolean; family: boolean; finish: boolean }
  | { kind: 'spool'; spoolId: string };

/** Which spools a plate may use (boards K26.10 and K26.29). Saves nothing. Draws nothing yet (PL9). */
@Component({
  selector: 'app-filament-picker',
  template: '',
})
export class FilamentPicker {
  readonly value = input.required<FilamentRule>();

  readonly spools = input.required<readonly { id: string; name: string }[]>();

  readonly chosen = output<FilamentRule>();

  readonly cancelled = output<void>();
}
