import { Component, ElementRef, computed, input, output, viewChild } from '@angular/core';

import { Icon } from '../icon/icon';
import { filterSummary } from './filter-summary';

/**
 * A filter with choices. Unused it shows its label; in use its value, with a cross beside it. The
 * caller opens the popover or sheet from `open`; an open one changes nothing on the chip.
 */
@Component({
  selector: 'app-filter-chip',
  imports: [Icon],
  host: { class: 'inline-flex' },
  template: `
    <button
      #trigger
      type="button"
      class="chip"
      aria-haspopup="dialog"
      [class]="isApplied() ? 'rounded-r-none border-r-0' : ''"
      [attr.aria-expanded]="expanded()"
      [attr.aria-label]="isApplied() ? 'Change filter: ' + summary() : null"
      (click)="open.emit(trigger)"
    >
      {{ summary() }}

      <app-icon name="down" [size]="15" />
    </button>

    @if (isApplied()) {
      <button
        type="button"
        class="chip rounded-l-none pr-[11px] pl-[9px] max-[900px]:min-w-11 max-[900px]:justify-center"
        [attr.aria-label]="'Remove filter: ' + summary()"
        (click)="removeAll()"
      >
        <app-icon name="x" [size]="15" />
      </button>
    }
  `,
})
export class FilterChip {
  readonly label = input.required<string>();

  readonly values = input<readonly string[]>([]);

  readonly expanded = input(false);

  readonly open = output<HTMLElement>();

  readonly remove = output<void>();

  private readonly trigger = viewChild.required<ElementRef<HTMLElement>>('trigger');

  protected readonly isApplied = computed(() => this.values().length > 0);

  protected readonly summary = computed(() => filterSummary(this.label(), this.values()));

  protected removeAll(): void {
    this.remove.emit();
    // The cross is about to go.
    this.trigger().nativeElement.focus();
  }
}
