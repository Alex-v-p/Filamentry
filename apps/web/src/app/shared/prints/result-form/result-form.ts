import { Component, input, output } from '@angular/core';

import type { ResultFormHost, ResultFormInput, ResultFormOutcome } from './result-form-types';

/** The one form for the result of a print (D6, "Result form"). */
@Component({
  selector: 'app-print-result-form',
  template: '',
  host: { class: 'block' },
})
export class PrintResultForm {
  readonly input = input.required<ResultFormInput>();

  readonly host = input.required<ResultFormHost>();

  readonly outcome = output<ResultFormOutcome>();
}
