/** The collection picker, name dialogs and menu: boards G50, G51. Built by the organise slice. */
import { Injectable } from '@angular/core';

import type { CollectionInfo } from '../data/library-types';

@Injectable({ providedIn: 'root' })
export class CollectionDialogs {
  /** "Add to collection" for these models. */
  addToCollection(_modelIds: string[], _origin: HTMLElement): void {}

  /** The plus next to "Collections". */
  create(_origin: HTMLElement): void {}

  /** "…" on a collection. */
  openMenu(_collection: CollectionInfo, _origin: HTMLElement): void {}
}
