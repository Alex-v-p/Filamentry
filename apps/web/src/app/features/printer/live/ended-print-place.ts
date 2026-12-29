import { Component, computed, input, output } from '@angular/core';

import { PrintResultForm } from '../../../shared/prints/result-form/result-form';
import type { PrintData } from './page-types';

@Component({
  selector: 'app-ended-print-place',
  imports: [PrintResultForm],
  template: `
    @for (id of [print().id]; track id) {
      <app-print-result-form host="panel" [input]="subject()" (outcome)="changed.emit()" />
    }
  `,
})
export class EndedPrintPlace {
  readonly print = input.required<PrintData>();
  readonly changed = output<void>();

  protected readonly subject = computed(() => ({
    use: 'confirm' as const,
    printId: this.print().id,
  }));
}
