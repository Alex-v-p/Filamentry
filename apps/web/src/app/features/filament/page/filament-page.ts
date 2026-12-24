import { Component, input } from '@angular/core';
import type { Params } from '@angular/router';

/** The Filament page: slots and all spools (A12, A15). */
@Component({
  selector: 'app-filament-page',
  template: '',
})
export class FilamentPage {
  /** Filters and order. It stays while a drawer covers the page, so the list doesn't move. */
  readonly query = input.required<Params>();
}
