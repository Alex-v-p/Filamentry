/** Favourites or Recently opened with nothing in it: boards G52.1 and G52.2. Built by the organise slice. */
import { Component, input } from '@angular/core';

@Component({
  selector: 'app-empty-list',
  template: ``,
})
export class EmptyList {
  readonly list = input.required<'favourites' | 'recent'>();
}
