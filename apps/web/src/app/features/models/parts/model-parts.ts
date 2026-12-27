/** Parts of a model with several (slice S6b). Built by another slice: until then it takes no place on the page. */
import { Component, input, output } from '@angular/core';

import type { components } from '../../../core/api/generated/api';

type PartsBlock = components['schemas']['PartsBlock'];

@Component({
  selector: 'app-model-parts',
  host: { class: 'contents' },
  template: '',
})
export class ModelParts {
  readonly modelId = input.required<string>();

  readonly parts = input.required<PartsBlock>();

  /** Something of the model was saved: the page reads it again. */
  readonly changed = output<void>();
}
