/** "Edit tags" and the tag dialog for several models: board G48. */
import { Injectable, inject } from '@angular/core';

import { Surfaces } from '../../../shared/ui/surface';
import { modelsText } from '../select/bulk-words';
import type { SelectableModel } from '../select/selected-models';
import { TagForm, TagFormData } from './tag-form';

@Injectable({ providedIn: 'root' })
export class TagDialog {
  private readonly surfaces = inject(Surfaces);

  /** `known` are models the caller has read already. */
  open(modelIds: string[], origin: HTMLElement, known: readonly SelectableModel[] = []): void {
    this.surfaces.open<TagForm, TagFormData>(TagForm, {
      kind: 'dialog',
      title: `Tags for ${modelsText(modelIds.length)}`,
      origin,
      data: { modelIds, known, reopen: () => this.open(modelIds, origin, known) },
    });
  }
}
