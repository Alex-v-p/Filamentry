/** Files of "Files and sources" (slice S5a); the links below them are the page's own. Built by another slice: until then it takes no place on the page. */
import { Component, input, output } from '@angular/core';

@Component({
  selector: 'app-model-files',
  host: { class: 'contents' },
  template: '',
})
export class ModelFiles {
  readonly modelId = input.required<string>();

  readonly revisionId = input.required<string | null>();

  /** Something of the model was saved: the page reads it again. */
  readonly changed = output<void>();
}
