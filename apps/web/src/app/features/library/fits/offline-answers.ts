/**
 * "Fits filament on hand" and "Filament needed" without a connection, from what the device kept
 * (D1, under G64).
 */
import { Component, computed, inject } from '@angular/core';

import { Clock } from '../../../core/format/clock';
import { Viewport } from '../../../core/shell/viewport';
import { ShowMore } from '../../../shared/ui/lists/show-more';
import { LibraryAddress } from '../data/library-address';
import { LibraryStore } from '../data/library-store';
import { FilterNoMatch } from '../filters/no-match';
import { GramMatches } from '../grams/gram-matches';
import { GramUnknowns } from '../grams/gram-unknowns';
import { filamentAsOf } from './filament-age';
import { FitRowView } from './fit-row';
import { FitSection } from './fit-section';
import { FitTile } from './fit-tile';
import { fitLine } from './fit-words';

@Component({
  selector: 'app-offline-answers',
  imports: [FilterNoMatch, FitRowView, FitSection, FitTile, GramMatches, GramUnknowns, ShowMore],
  templateUrl: './offline-answers.html',
  host: { class: 'block' },
})
export class OfflineAnswers {
  protected readonly address = inject(LibraryAddress);

  protected readonly store = inject(LibraryStore);

  protected readonly viewport = inject(Viewport);

  private readonly clock = inject(Clock);

  protected readonly view = this.store.offlineView;

  /** Nothing is left in any part, so the page says so as it does online. */
  protected readonly isWithoutAny = computed(() => {
    const view = this.view();

    if (!view) {
      return false;
    }

    const { fits, grams, unchecked } = view;
    const parts = [
      fits?.fits,
      fits?.cannot_judge,
      fits?.does_not_fit,
      grams?.matches,
      grams?.no_estimate,
      grams?.material_unknown,
      unchecked,
    ];

    return parts.every((rows) => !rows?.length);
  });

  protected readonly asOf = computed(() => {
    const at = this.view()?.filamentAt;

    return at === null || at === undefined ? null : filamentAsOf(at, this.clock.now());
  });

  protected readonly fittingIds = computed(
    () => new Map(this.view()?.fits?.fits.map((row) => [row.model.id, row])),
  );

  protected readonly tiles = computed(() =>
    this.store.models().map((model) => {
      const verdict = this.fittingIds().get(model.id)?.verdict ?? null;

      return { model, verdict, line: verdict ? fitLine(verdict) : null };
    }),
  );

  protected readonly listedIds = computed(() => {
    const fits = this.view()?.fits;
    const rows = fits
      ? [...fits.fits, ...fits.cannot_judge, ...fits.does_not_fit]
      : (this.view()?.unchecked ?? []);

    return rows.map((row) => row.model.id);
  });
}
