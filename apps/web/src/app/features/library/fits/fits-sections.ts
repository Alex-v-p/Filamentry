/** "Fits filament on hand": boards G73 and G77. */
import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  signal,
} from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { randomId } from '../../../core/api/random-id';
import { Viewport } from '../../../core/shell/viewport';
import { LoadContent, LoadSkeleton, LoadState } from '../../../shared/ui/feedback';
import { ShowMore } from '../../../shared/ui/lists/show-more';
import { Toasts } from '../../../shared/ui/toast';
import { LibraryAddress } from '../data/library-address';
import { LibraryStore } from '../data/library-store';
import { FilterNoMatch } from '../filters/no-match';
import { askedNow, showAnswers } from '../filters/shown-answers';
import { injectStepFailed } from '../filters/step-failed';
import { GramMatches } from '../grams/gram-matches';
import { askGrams } from '../grams/gram-results';
import { GramUnknowns } from '../grams/gram-unknowns';
import { LibrarySkeleton } from '../states/library-skeleton';
import { FitRow, askFits, withVerdicts } from './fit-results';
import { FitRowView } from './fit-row';
import { FitSection } from './fit-section';
import { FitTile } from './fit-tile';
import { fitLine } from './fit-words';

@Component({
  selector: 'app-fits-sections',
  imports: [
    FilterNoMatch,
    FitRowView,
    FitSection,
    FitTile,
    GramMatches,
    GramUnknowns,
    LibrarySkeleton,
    LoadContent,
    LoadSkeleton,
    LoadState,
    ShowMore,
  ],
  templateUrl: './fits-sections.html',
  host: { class: 'block' },
})
export class FitsSections {
  protected readonly address = inject(LibraryAddress);

  protected readonly store = inject(LibraryStore);

  protected readonly viewport = inject(Viewport);

  private readonly api = inject(ApiClient);

  private readonly toasts = inject(Toasts);

  private readonly injector = inject(Injector);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  protected readonly answer = askFits(this.address);

  /** With "Filament needed" on too, the fitting ones are rows of grams. */
  protected readonly grams = askGrams(this.address);

  protected readonly hasGrams = computed(() => !!this.address.filters().maxg);

  /** Both answers as one, so that the sections never mix a loaded and a failed one. */
  protected readonly shownAnswer = showAnswers(this.address, this.answer, () =>
    this.hasGrams() ? this.grams : null,
  );

  protected readonly onStepFailed = injectStepFailed(this.address, () => this.shownAnswer.reload());

  /** Null while "Filament needed" is off or its first answer isn't there. */
  protected readonly gramRows = computed(() =>
    this.hasGrams() ? (this.grams.data() ?? null) : null,
  );

  protected readonly isChecking = signal(false);

  /** Read out after "Check again". */
  protected readonly announcement = signal('');

  protected readonly cannotJudge = computed(() => this.answer.data()?.cannot_judge ?? []);

  protected readonly doesNotFit = computed(() => this.answer.data()?.does_not_fit ?? []);

  protected readonly isWithoutAny = computed(() => {
    const data = this.answer.data();

    return !!data && !data.fits.length && !data.cannot_judge.length && !data.does_not_fit.length;
  });

  private readonly fitting = computed(
    () => new Map((this.answer.data()?.fits ?? []).map((row) => [row.model.id, row])),
  );

  /** The models of the list that still fit, as tiles. */
  protected readonly tiles = computed(() => {
    const hasAnswer = !!this.answer.data();

    return this.store
      .models()
      .filter((model) => !hasAnswer || this.fitting().has(model.id))
      .map((model) => {
        const verdict = this.fitting().get(model.id)?.verdict ?? null;

        return { model, verdict, line: verdict ? fitLine(verdict) : null };
      });
  });

  /**
   * Fitting models that are rows: all of them on a phone, and on a computer those that the list
   * doesn't have, such as one that fits after "Check again".
   */
  protected readonly fittingRows = computed<FitRow[]>(() => {
    const rows = this.answer.data()?.fits ?? [];

    if (this.viewport.isPhone()) {
      return rows;
    }

    const models = this.store.models();

    if (models.length < (this.store.total() ?? 0)) {
      return [];
    }

    const listed = new Set(models.map((model) => model.id));

    return rows.filter((row) => !listed.has(row.model.id));
  });

  protected readonly listedIds = computed(() => {
    const data = this.answer.data();

    return data
      ? [...data.fits, ...data.cannot_judge, ...data.does_not_fit].map((row) => row.model.id)
      : [];
  });

  protected readonly doesNotFitLine = computed(() =>
    this.address.filters().loaded
      ? 'With the spools in the printer.'
      : 'With what is free on your spools.',
  );

  /** Every model that ran out of time, in one go. */
  protected checkAgain(): void {
    const late = this.cannotJudge().filter((row) => row.verdict.reason?.code === 'check_ran_out');

    if (this.isChecking() || late.length === 0) {
      return;
    }

    const firstPlace = this.cannotJudge().indexOf(late[0]);
    const asked = askedNow(this.address);
    const body = {
      model_ids: late.map((row) => row.model.id),
      loaded_only: this.address.filters().loaded,
    };

    this.isChecking.set(true);
    this.api
      .post('/api/v1/catalogue/fits/check-again', { body, idempotencyKey: randomId() })
      .subscribe({
        next: ({ verdicts }) => {
          this.isChecking.set(false);

          // Another question by now: these verdicts answer the earlier one.
          if (askedNow(this.address) !== asked || this.answer.loadedFor() !== asked) {
            return;
          }

          // Into the answer as it is now, which may be newer than at the click.
          this.answer.change((data) => withVerdicts(data, verdicts));

          const next = this.answer.data()!;

          this.announce(next.fits.length, next.cannot_judge.length, next.does_not_fit.length);
          this.focusRow(firstPlace);
        },
        error: () => {
          this.isChecking.set(false);
          this.toasts.error('The list didn’t load.', {
            action: { label: 'Try again', run: () => this.checkAgain() },
          });
        },
      });
  }

  private announce(fits: number, cannotJudge: number, doesNotFit: number): void {
    const first = fits === 1 ? '1 model fits' : `${fits} models fit`;

    this.announcement.set(`${first}. Can’t tell for ${cannotJudge}. Doesn’t fit, ${doesNotFit}.`);
  }

  /** The row that took the place of the first one that was checked. */
  private focusRow(place: number): void {
    afterNextRender(
      () => {
        const links = (section: string) =>
          this.element.querySelectorAll<HTMLElement>(
            `[data-section="${section}"] [data-model-link]`,
          );
        const unknown = links('cannot-judge');
        const next = unknown[Math.min(place, unknown.length - 1)] ?? links('does-not-fit')[0];

        next?.focus();
      },
      { injector: this.injector },
    );
  }
}
