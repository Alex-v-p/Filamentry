/** "Save this search" and the menu of a saved search: board G52. Built by the organise slice. */
import { Injectable } from '@angular/core';

import type { LibraryQuestion } from '../data/library-query';

@Injectable({ providedIn: 'root' })
export class SaveSearch {
  save(_question: LibraryQuestion, _origin: HTMLElement): void {}

  /** "…" on a saved search, in the contents list and beside its title. */
  openMenu(_searchId: string, _origin: HTMLElement): void {}
}
