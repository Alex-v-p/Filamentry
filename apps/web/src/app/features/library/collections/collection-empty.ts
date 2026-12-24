/** A collection without models: board G51.10. Built by the organise slice. */
import { Component, input } from '@angular/core';

@Component({
  selector: 'app-collection-empty',
  template: ``,
})
export class CollectionEmpty {
  readonly collectionId = input.required<string>();
}
