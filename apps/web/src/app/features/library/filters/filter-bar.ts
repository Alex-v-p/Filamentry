/** The chips, the filters in use and the sort button. Built by the filters slice. */
import { Component } from '@angular/core';

import { SortMenu } from '../sort/sort-menu';

@Component({
  selector: 'app-filter-bar',
  imports: [SortMenu],
  template: `<app-sort-menu />`,
})
export class FilterBar {}
