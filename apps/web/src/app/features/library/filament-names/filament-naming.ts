/** Opens "Set colour" and "Set material". */
import { Injectable, inject } from '@angular/core';

import { Surfaces } from '../../../shared/ui/surface';
import { FilamentNameData, FilamentNameDialog } from './filament-name-dialog';
import { FACT_WORDS, FilamentFact } from './filament-name-words';

@Injectable({ providedIn: 'root' })
export class FilamentNaming {
  private readonly surfaces = inject(Surfaces);

  open(plateId: string, fact: FilamentFact, subject: string, origin: HTMLElement): void {
    this.surfaces.open<FilamentNameDialog, FilamentNameData>(FilamentNameDialog, {
      kind: 'dialog',
      title: FACT_WORDS[fact].title,
      origin,
      data: { plateId, fact, subject, reopen: () => this.open(plateId, fact, subject, origin) },
    });
  }
}
