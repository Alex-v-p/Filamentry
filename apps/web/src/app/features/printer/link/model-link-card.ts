import { Component, input, output } from '@angular/core';

import type { components } from '../../../core/api/generated/api';

type AttemptView = components['schemas']['AttemptView'];

/**
 * "Yes, link it", "Choose another", "It's not in my library", and the linked model (D6, "Which model
 * is this?"). Slice S5 fills it; S4 places it.
 */
@Component({
  selector: 'app-model-link-card',
  template: '',
  host: { class: 'block' },
})
export class ModelLinkCard {
  readonly print = input.required<AttemptView>();

  /** The link changed: the page reads the print again. */
  readonly changed = output<void>();
}
