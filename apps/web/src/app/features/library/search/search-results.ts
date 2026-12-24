/** The results of a search: boards A3, A5, G22 to G28. Built by the search slice. */
import { Component, input } from '@angular/core';

@Component({
  selector: 'app-search-results',
  template: ``,
})
export class SearchResults {
  /** The words searched for. The models and the outcome are those of `LibraryStore`. */
  readonly text = input.required<string>();
}
