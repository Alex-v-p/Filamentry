/** The "Plates" block of the revision that is shown (slice S5a). Built by another slice: until then it takes no place on the page. */
import { Component, input, output } from '@angular/core';

@Component({
  selector: 'app-plates-block',
  host: { class: 'contents' },
  template: '',
})
export class PlatesBlock {
  readonly modelId = input.required<string>();

  readonly revisionId = input.required<string | null>();

  /** Something of the model was saved: the page reads it again. */
  readonly changed = output<void>();
}
