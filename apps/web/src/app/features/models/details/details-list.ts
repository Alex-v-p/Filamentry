import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Connection } from '../../../core/shell/connection';
import { Surfaces } from '../../../shared/ui/surface';
import { sizeText } from '../../../shared/viewer/size-text';
import { ModelStore } from '../data/model-store';
import { sidesOf, sizeWords } from '../data/model-words';
import { PLATE_FIGURES_IS_BUILT, PlateFigures } from '../plates/plate-figures';
import { openUnitDialog } from '../units/unit-dialog';
import { DescriptionSuggestions } from './description-suggestions';
import { materialNote, materialText, otherNamesText, showsLicence, sizeSetOn } from './detail-rows';

@Component({
  selector: 'app-details-list',
  imports: [DescriptionSuggestions, PlateFigures, RouterLink],
  templateUrl: './details-list.html',
})
export class DetailsList {
  protected readonly store = inject(ModelStore);

  protected readonly connection = inject(Connection);

  private readonly surfaces = inject(Surfaces);

  protected readonly showsFigures = PLATE_FIGURES_IS_BUILT;

  protected readonly isNamesOpen = signal(false);

  protected readonly size = computed(() => {
    const data = this.store.data();

    return data ? sizeWords(data.size, sizeSetOn(data, Date.now())) : null;
  });

  /** With several parts the page has no revision of its own: each part has its own size. */
  protected readonly canChangeSize = computed(() => {
    const data = this.store.data();

    return !!data && (data.shown !== null || data.revisions.length === 0);
  });

  protected readonly inFile = computed(() => {
    const inFile = this.store.data()?.size?.in_file;

    return inFile ? sizeText(sidesOf(inFile)) : null;
  });

  protected readonly material = computed(() => materialText(this.store.data()?.material ?? null));

  protected readonly materialNote = computed(() =>
    materialNote(this.store.data()?.material ?? null),
  );

  protected readonly otherNames = computed(() =>
    otherNamesText(this.store.data()?.model.other_names ?? [], this.isNamesOpen()),
  );

  protected readonly showsLicence = computed(() => {
    const data = this.store.data();

    return data ? showsLicence(data) : false;
  });

  protected changeSize(origin: EventTarget | null): void {
    openUnitDialog(
      this.surfaces,
      { store: this.store, revisionId: this.store.data()!.shown },
      origin as HTMLElement,
    );
  }
}
