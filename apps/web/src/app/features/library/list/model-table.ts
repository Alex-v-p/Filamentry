/** The list view (board G41): the same models as rows of facts. Not on a phone. */
import { Component, input } from '@angular/core';

import type { ModelSummary } from '../data/library-types';

@Component({
  selector: 'app-model-table',
  template: '',
})
export class ModelTable {
  readonly models = input.required<readonly ModelSummary[]>();
}
