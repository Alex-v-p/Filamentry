/** Estimate in Details: one plate's figures and their buttons (slice S5a). Built by another slice: until then it takes no place on the page. */
import { Component, input, output } from '@angular/core';

/** Without it the row "Estimate" stays closed. */
export const PLATE_FIGURES_IS_BUILT = false;

@Component({
  selector: 'app-plate-figures',
  host: { class: 'contents' },
  template: '',
})
export class PlateFigures {
  readonly modelId = input.required<string>();

  readonly revisionId = input.required<string | null>();

  /** Something of the model was saved: the page reads it again. */
  readonly changed = output<void>();
}
