/** The sort button and its menu: board G40. Built by the filters slice. */
import { Component, input } from '@angular/core';

@Component({
  selector: 'app-sort-menu',
  template: ``,
})
export class SortMenu {
  /** "View" of Recently opened: how it shows, but no order. */
  readonly viewOnly = input(false);
}
