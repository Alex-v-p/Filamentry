import { Component, computed, input, output } from '@angular/core';

import type { ResultFormOutcome } from '../../../shared/prints/result-form/result-form-types';
import { PrintResultForm } from '../../../shared/prints/result-form/result-form';
import type { PrintData } from './page-types';

@Component({
  selector: 'app-ended-print-place',
  imports: [PrintResultForm],
  template: `
    @for (id of [print().id]; track id) {
      <app-print-result-form
        host="panel"
        [input]="subject()"
        (editing)="editing.emit()"
        (outcome)="changed.emit($event)"
      />
    }
  `,
})
export class EndedPrintPlace {
  readonly print = input.required<PrintData>();
  readonly editing = output<void>();
  readonly changed = output<ResultFormOutcome>();
  private readonly printId = computed(() => this.print().id);

  protected readonly subject = computed(() => ({
    use: 'confirm' as const,
    printId: this.printId(),
  }));
}
