/** The rows of "Filament needed": boards G36 and G37. */
import { Component, computed, inject } from '@angular/core';

import { LoadContent, LoadSkeleton, LoadState } from '../../../shared/ui/feedback';
import { LibraryAddress } from '../data/library-address';
import { FilterNoMatch } from '../filters/no-match';
import { showAnswers } from '../filters/shown-answers';
import { injectStepFailed } from '../filters/step-failed';
import { LibrarySkeleton } from '../states/library-skeleton';
import { GramMatches } from './gram-matches';
import { askGrams } from './gram-results';
import { GramUnknowns } from './gram-unknowns';

@Component({
  selector: 'app-gram-rows',
  imports: [
    FilterNoMatch,
    GramMatches,
    GramUnknowns,
    LibrarySkeleton,
    LoadContent,
    LoadSkeleton,
    LoadState,
  ],
  host: { class: 'block' },
  template: `
    <app-load-state
      [resource]="shownAnswer"
      failedTitle="Your library didn’t load"
      safeText="Your models and files are safe."
      what="Loading the library"
      (loaded)="address.rowsLoaded()"
      (stepFailed)="onStepFailed()"
    >
      <ng-template appLoadSkeleton>
        <app-library-skeleton />
      </ng-template>

      <ng-template appLoadContent>
        @if (answer.data(); as rows) {
          @if (isWithoutAny()) {
            <app-filter-no-match />
          } @else {
            <div class="col g32">
              <app-gram-matches [rows]="rows.matches" />

              <app-gram-unknowns [answer]="rows" />
            </div>
          }
        }
      </ng-template>
    </app-load-state>
  `,
})
export class GramRows {
  protected readonly address = inject(LibraryAddress);

  protected readonly answer = askGrams(this.address);

  protected readonly shownAnswer = showAnswers(this.address, this.answer);

  protected readonly onStepFailed = injectStepFailed(this.address, () => this.shownAnswer.reload());

  protected readonly isWithoutAny = computed(() => {
    const rows = this.answer.data();

    return (
      !!rows && !rows.matches.length && !rows.no_estimate.length && !rows.material_unknown.length
    );
  });
}
