import { _IdGenerator } from '@angular/cdk/a11y';
import { Component, inject, input, output } from '@angular/core';

import type { CompareShown } from './compare-types';

export interface SwitchChoice {
  value: CompareShown;
  text: string;
  /** Why it is grey. It can still get the focus, and the reason stands below. */
  unavailable: string | null;
}

/** Side by side or Overlay; on a phone one, the other, or both. */
@Component({
  selector: 'app-view-switch',
  host: { class: 'block' },
  template: `
    <div
      class="seg max-[640px]:grid max-[640px]:grid-flow-col max-[640px]:auto-cols-fr"
      role="group"
      [attr.aria-label]="label()"
    >
      @for (choice of choices(); track choice.value) {
        <button
          type="button"
          class="justify-center max-[640px]:h-11 max-[640px]:px-1"
          [class.text-ink-2]="choice.unavailable"
          [class.cursor-not-allowed]="choice.unavailable"
          [attr.aria-pressed]="choice.value === shown()"
          [attr.aria-disabled]="choice.unavailable ? true : null"
          [attr.aria-describedby]="choice.unavailable ? reasonId : null"
          (click)="choose(choice)"
        >
          {{ choice.text }}
        </button>
      }
    </div>

    @for (choice of choices(); track choice.value) {
      @if (choice.unavailable) {
        <p class="s m mt-2" [id]="reasonId">{{ choice.unavailable }}</p>
      }
    }
  `,
})
export class ViewSwitch {
  readonly label = input.required<string>();

  readonly choices = input.required<readonly SwitchChoice[]>();

  readonly shown = input.required<CompareShown>();

  readonly chosen = output<CompareShown>();

  protected readonly reasonId = inject(_IdGenerator).getId('switch-reason-');

  protected choose({ value, unavailable }: SwitchChoice): void {
    if (!unavailable && value !== this.shown()) {
      this.chosen.emit(value);
    }
  }
}
