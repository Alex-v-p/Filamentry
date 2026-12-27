import { Component, computed, effect, inject, input, untracked } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { NavigationEnd, Router, RouterLink } from '@angular/router';
import { filter } from 'rxjs';

import { Clock } from '../../../core/format/clock';
import { SaveActions } from '../../../core/saves/save-actions';
import { PageChrome } from '../../../core/shell/page-chrome';
import { Viewport } from '../../../core/shell/viewport';
import { SkeletonRows } from '../../../shared/ui/feedback/skeletons';
import { MovesFocusOn, Surfaces } from '../../../shared/ui/surface';
import { filamentLinks } from '../data/filament-links';
import { openCorrectAmountDialog } from '../forms/correct-amount-dialog';
import { openEmptyWeightDialog } from '../forms/empty-weight-dialog';
import { dayMonth } from '../forms/dates';
import { SpoolChanges } from '../forms/spool-changes';
import { UsedUp } from '../forms/used-up';
import { createSpoolData } from './spool-data';
import { SpoolDetailsList } from './spool-details';
import { SpoolFigures } from './spool-figures';
import { SpoolHeader } from './spool-header';
import { SpoolHistory } from './spool-history';
import { SpoolNote } from './spool-note';
import { SpoolReservations } from './spool-reservations';
import type { SpoolData } from './spool-words';

/** One spool (H1, H2, H36, H40). */
@Component({
  selector: 'app-spool-page',
  imports: [
    MovesFocusOn,
    RouterLink,
    SkeletonRows,
    SpoolDetailsList,
    SpoolFigures,
    SpoolHeader,
    SpoolHistory,
    SpoolNote,
    SpoolReservations,
  ],
  host: { class: 'block' },
  template: `
    @if (data(); as data) {
      <div class="col g24">
        @if (data.page.retired_at; as retiredAt) {
          <div class="note row g12 wrap" role="status">
            <p class="grow">{{ data.spool.label }} is used up since {{ day(retiredAt) }}.</p>

            <button type="button" class="btn sm" (click)="useAgain(data)">Use again</button>
          </div>
        }

        <app-spool-header [data]="data" />

        <div class="grid gap-10 lg:grid-cols-[minmax(0,1fr)_20rem]">
          <div class="col g32 min-w-0">
            <app-spool-note [data]="data" [history]="spoolData.history.data()?.items ?? []" />

            <app-spool-figures [data]="data" />

            @if (data.page.amount.certainty === 'unknown' && !data.page.retired_at) {
              @if (data.page.last_weighing?.empty_weight_missing) {
                <button type="button" class="btn self-start" (click)="enterEmptyWeight($event)">
                  Enter the empty weight
                </button>
              } @else {
                <button type="button" class="btn self-start" (click)="enterRoughAmount()">
                  Enter a rough amount
                </button>
              }
            }

            <app-spool-reservations [page]="data.page" />

            <app-spool-history
              [history]="spoolData.history"
              [holds]="data.page.holds"
              [canCorrect]="!data.page.retired_at && data.page.amount.certainty !== 'unknown'"
              (correct)="correct()"
              (undo)="undo($event)"
              (showMore)="spoolData.showMore()"
            />
          </div>

          <app-spool-details [data]="data" />
        </div>
      </div>
    } @else if (problem(); as problem) {
      <div class="col g12 items-start" role="alert">
        @if (problem.status === 404) {
          <h1 class="t2">This spool isn’t here</h1>

          <p class="m">
            It was deleted, or the link is wrong. Used up spools are under the list on Filament.
          </p>
        } @else {
          <h1 class="t2">{{ failedTitle() }}</h1>

          <p class="m">Nothing is lost. Try again, or go back to the list.</p>

          <button type="button" class="btn" appMovesFocusOn (click)="spoolData.reload()">
            Try again
          </button>
        }

        <a class="btn" [routerLink]="filament">Back to Filament</a>
      </div>
    } @else {
      <app-skeleton-rows />

      <p class="sr" role="status">Loading</p>
    }
  `,
})
export class SpoolPage {
  private readonly surfaces = inject(Surfaces);

  private readonly usedUp = inject(UsedUp);

  private readonly changes = inject(SpoolChanges);

  private readonly saveActions = inject(SaveActions);

  private readonly clock = inject(Clock);

  protected readonly viewport = inject(Viewport);

  readonly id = input.required<string>();

  protected readonly filament = filamentLinks.filament;

  protected readonly spoolData = createSpoolData(() => this.id());

  protected readonly data = computed<SpoolData | null>(() => {
    const page = this.spoolData.page.data();
    const spool = this.spoolData.description.data();

    return page && spool ? { page, spool } : null;
  });

  protected readonly problem = computed(
    () => this.spoolData.page.problem() ?? this.spoolData.description.problem(),
  );

  protected readonly failedTitle = computed(() => {
    const label = this.spoolData.description.data()?.label;

    return `${label ?? 'This spool'} didn’t load`;
  });

  constructor() {
    inject(PageChrome).describe(() => {
      const label = this.spoolData.description.data()?.label;

      return label ? { title: label } : {};
    });

    // A drawer that changed this spool was closed again.
    inject(Router)
      .events.pipe(
        filter((event) => event instanceof NavigationEnd),
        takeUntilDestroyed(),
      )
      .subscribe(() => this.spoolData.reload());

    const revisionAtOpening = this.changes.revision();

    effect(() => {
      if (this.changes.revision() > revisionAtOpening) {
        untracked(() => this.spoolData.reload());
      }
    });
  }

  protected day(instant: string): string {
    return dayMonth(instant, this.clock.now());
  }

  protected useAgain(data: SpoolData): void {
    void this.usedUp.useAgain(data.page.spool);
  }

  protected undo(eventId: string): void {
    void this.saveActions.run(this.changes.undo(eventId, 'Empty weight changed', () => 'Undone'));
  }

  protected correct(): void {
    openCorrectAmountDialog(this.surfaces, { spoolId: this.id(), mode: 'correct' });
  }

  protected enterEmptyWeight(event: Event): void {
    const origin = event.currentTarget as HTMLElement;

    openEmptyWeightDialog(this.surfaces, { spoolId: this.id(), origin });
  }

  protected enterRoughAmount(): void {
    openCorrectAmountDialog(this.surfaces, { spoolId: this.id(), mode: 'rough' });
  }
}
