import {
  Component,
  computed,
  effect,
  inject,
  signal,
  untracked,
  Injector,
  runInInjectionContext,
} from '@angular/core';
import { takeUntilDestroyed, toObservable, toSignal } from '@angular/core/rxjs-interop';
import { form } from '@angular/forms/signals';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { Observable, catchError, debounceTime, map, of, switchMap, tap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import { LoadContent, LoadSkeleton, LoadState, SkeletonRows } from '../../../shared/ui/feedback';
import {
  DateTimeFields,
  DayAndTime,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
  dayAndTimeRules,
  localMoment,
  resolveLocalTime,
} from '../../../shared/ui/forms';
import { protectChanges } from '../../../shared/ui/surface';
import { plannerLinks } from '../data/planner-links';
import { DayTimeline } from '../timeline/day-timeline';
import { createWhen, plateName, timelineBars, timelineWords } from '../rules/plan-words';

type FitView = components['schemas']['FitView'];

type FitPlate = components['schemas']['FitPlateView'];

type FitAnswers = components['schemas']['FitAnswers'];

type Answer = components['schemas']['FitCheckAnswer'];

type Reason = components['schemas']['FitReason'];

type Preview = components['schemas']['PreviewView'];

interface PlateAnswer {
  parts: Record<string, Answer | null>;
  reason: Reason | null;
  note: string;
}

type Moves =
  | { kind: 'none' }
  | { kind: 'busy' }
  | { kind: 'failed' }
  // Accepting was refused: what is shown was calculated from something that has changed.
  | { kind: 'changed' }
  | { kind: 'found'; view: Preview };

const ANSWERS: { value: Answer; words: string }[] = [
  { value: 'fits', words: 'Fits' },
  { value: 'does_not_fit', words: 'Doesn’t fit' },
  { value: 'not_sure', words: 'Not sure yet' },
];

const REASONS: { value: Reason; words: string }[] = [
  { value: 'too_tight', words: 'Too tight' },
  { value: 'too_loose', words: 'Too loose' },
  { value: 'something_else', words: 'Something else' },
];

const PREVIEW_DELAY_MS = 500;

/** The fit check of the test prints (boards K6 to K9). The answer confirms no print. */
@Component({
  selector: 'app-planner-fit-page',
  imports: [
    Button,
    DateTimeFields,
    DayTimeline,
    LoadContent,
    LoadSkeleton,
    LoadState,
    RouterLink,
    SkeletonRows,
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
  ],
  templateUrl: './fit-page.html',
  host: { class: 'block' },
})
export class FitPage {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly router = inject(Router);

  private readonly route = inject(ActivatedRoute);

  protected readonly connection = inject(Connection);

  protected readonly viewport = inject(Viewport);

  protected readonly planner = plannerLinks.plan;

  protected readonly answerChoices = ANSWERS;

  protected readonly reasons = REASONS;

  protected readonly when = createWhen();

  protected readonly plateName = plateName;

  protected readonly bars = timelineBars;

  private readonly plate = toSignal(
    this.route.queryParamMap.pipe(map((query) => query.get('plate'))),
    { initialValue: this.route.snapshot.queryParamMap.get('plate') },
  );

  protected readonly check = createResource<string, FitView>({
    params: () => this.plate() ?? '',
    load: (plate) => this.api.get('/api/v1/planner/fit', { query: { plate: plate || undefined } }),
  });

  protected readonly answers = signal<Record<string, PlateAnswer>>({});

  private readonly injector = inject(Injector);
  private dayField(at?: string | null) {
    const value = signal<DayAndTime>(at ? localMoment(Date.parse(at)) : { day: null, time: null });
    return runInInjectionContext(this.injector, () => form(value, (path) => dayAndTimeRules(path)));
  }
  protected readonly ready = signal<Record<string, ReturnType<FitPage['dayField']>>>({});

  protected readonly saving = signal(false);

  protected readonly isDirty = signal(false);

  protected readonly moves = signal<Moves>({ kind: 'none' });

  protected readonly plates = computed(() => this.check.data()?.plates ?? []);

  protected readonly openPlates = computed(() => this.plates().filter((one) => one.can_answer));

  /** Every test of the check, also one that is still to be printed (D5, "Fit checks"). */
  protected readonly isAnswered = computed(
    () =>
      this.plates().length > 0 &&
      this.plates().every(
        (one) =>
          one.can_answer &&
          one.parts.every((part) => {
            const answer = this.answerOf(one, part.part_id);

            return answer !== null && answer !== 'not_sure';
          }),
      ),
  );

  protected readonly misfits = computed(() =>
    this.openPlates().filter((one) => this.misfitParts(one).length > 0),
  );

  protected readonly allFit = computed(() => this.isAnswered() && this.misfits().length === 0);

  /** The preview takes one test, so only then can the new plan be shown and accepted. */
  protected readonly showsMoves = computed(() => this.isAnswered() && this.misfits().length === 1);

  protected readonly hasSeveralMisfits = computed(
    () => this.isAnswered() && this.misfits().length > 1,
  );

  protected readonly isTentative = computed(() => {
    const state = this.moves();

    return state.kind === 'found' && state.view.rows.some((row) => row.times.end_is_tentative);
  });

  protected readonly canAccept = computed(() => {
    const state = this.moves();

    return state.kind === 'found' && state.view.offer !== null;
  });

  private readonly useSchedule = signal(false);

  protected readonly feedback = new SubmitFeedback({
    validate: () => {
      if (this.connection.isOffline()) {
        return [{ message: 'Reconnect to save the fit.' }];
      }

      if (!this.collect()) {
        return [{ field: 'plates', message: 'Choose a fit answer for at least one part.' }];
      }

      const issues = [];
      for (const plate of this.openPlates()) {
        const id = plate.plate.run_id;
        if (
          this.noteOf(plate).trim() &&
          !plate.parts.some((part) => this.answerOf(plate, part.part_id))
        ) {
          issues.push({
            field: 'note.' + id,
            message: plateName(plate.plate) + ' needs a fit answer to save this note.',
          });
        }
        const { day, time } = this.ready()[id]().value();
        if (this.misfitParts(plate).length && (day || time) && !this.newVersionAt(plate)) {
          issues.push({
            field: 'ready.' + id,
            message: 'Enter a valid day and time or clear both.',
          });
        }
      }
      if (issues.length) return issues;

      if (this.useSchedule() && !this.canAccept()) {
        return [{ message: 'No schedule is ready. You can still save the answer.' }];
      }

      return [];
    },
    revision: this.answers,
    submit: () => (this.useSchedule() ? this.accept() : this.save()),
    review: () => this.check.reload(),
  });

  protected submit(useSchedule = false): void {
    this.useSchedule.set(useSchedule);
    void this.feedback.submit();
  }

  private readonly previewRequest = computed(() => {
    const [first] = this.misfits();

    if (!this.showsMoves() || !first) {
      return null;
    }

    return JSON.stringify({
      kind: 'fit',
      run_id: first.plate.run_id,
      part_ids: this.misfitParts(first),
      new_version_at: this.newVersionAt(first),
    });
  });

  /** Raised to ask for the preview again with the same answers. */
  private readonly round = signal(0);

  private readonly previewQuestion = computed(() => ({
    request: this.previewRequest(),
    round: this.round(),
  }));

  constructor() {
    protectChanges(() => (this.isDirty() ? 'You haven’t saved your answers.' : null));

    effect(() => {
      const view = this.check.data();

      // Never over what the owner typed.
      if (view && !untracked(this.isDirty)) {
        untracked(() => this.fill(view));
      }
    });

    effect(() => {
      // Choosing a date or time is a change to save too.
      if (Object.values(this.ready()).some((field) => field().dirty())) {
        untracked(() => this.isDirty.set(true));
      }
    });

    toObservable(this.previewQuestion)
      .pipe(
        tap(({ request }) => this.moves.set({ kind: request ? 'busy' : 'none' })),
        debounceTime(PREVIEW_DELAY_MS),
        switchMap(({ request }) => this.askMoves(request)),
        takeUntilDestroyed(),
      )
      .subscribe((state) => this.moves.set(state));
  }

  protected answerOf(plate: FitPlate, partId: string): Answer | null {
    return this.answers()[plate.plate.run_id]?.parts[partId] ?? null;
  }

  protected reasonOf(plate: FitPlate): Reason | null {
    return this.answers()[plate.plate.run_id]?.reason ?? null;
  }

  protected noteOf(plate: FitPlate): string {
    return this.answers()[plate.plate.run_id]?.note ?? '';
  }

  protected misfitParts(plate: FitPlate): string[] {
    return plate.parts
      .filter((part) => this.answerOf(plate, part.part_id) === 'does_not_fit')
      .map((part) => part.part_id);
  }

  protected choose(plate: FitPlate, partId: string, answer: Answer): void {
    const parts = { ...this.answers()[plate.plate.run_id]?.parts, [partId]: answer };

    this.change(plate, { parts });
    this.feedback.corrected('plates');
  }

  protected change(plate: FitPlate, changes: Partial<PlateAnswer>): void {
    const id = plate.plate.run_id;
    const before = this.answers()[id] ?? { parts: {}, reason: null, note: '' };

    this.answers.update((all) => ({ ...all, [id]: { ...before, ...changes } }));
    this.isDirty.set(true);
  }

  protected typed(event: Event): string {
    return (event.target as HTMLTextAreaElement).value;
  }

  protected save(): void {
    const answers = this.collect();

    if (!answers) {
      return;
    }

    const next = this.check.data()?.next_plate;

    this.saving.set(true);

    void this.saves.run<components['schemas']['FitSaved']>({
      doing: 'saving your answers',
      notDone: 'Your answers aren’t saved.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/fit', { body: answers, idempotencyKey }),
      done: (saved) => {
        this.leave();

        let text = 'Fit saved';

        if (saved?.all_fit && next) {
          text = `Fit saved. Next is ${plateName(next)}`;
        } else if (saved?.needs_new_plan) {
          text = 'Fit saved. See the change on the planner';
        }

        return { text };
      },
      refused: (problem) => {
        this.saving.set(false);
        this.feedback.refuse(problem);
        this.feedback.present(false);
      },
    });
  }

  protected accept(): void {
    const state = this.moves();
    const fit = this.collect();

    if (state.kind !== 'found' || !state.view.offer || !fit) {
      return;
    }

    const offer = state.view.offer;

    this.saving.set(true);

    void this.saves.run<components['schemas']['AcceptedView']>({
      doing: 'accepting the plan',
      notDone: 'The plan wasn’t accepted. Nothing was reserved.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/plan/accept-change', {
          body: { offer, fit },
          idempotencyKey,
        }),
      done: () => {
        this.leave();

        return { text: 'New plan accepted' };
      },
      refused: (problem) => {
        this.saving.set(false);

        this.feedback.refuse(problem);
        this.feedback.present(false);
        if (problem.code === 'plan_changed') {
          this.moves.set({ kind: 'changed' });
          this.check.reload();
        }
      },
      // The same offer would be refused again.
      refusedAction: { label: 'Calculate again', run: () => this.calculateAgain() },
    });
  }

  protected calculateAgain(): void {
    this.round.update((count) => count + 1);
  }

  private askMoves(request: string | null): Observable<Moves> {
    if (!request) {
      return of({ kind: 'none' });
    }

    return this.api
      .post('/api/v1/planner/previews', { body: { change: JSON.parse(request) } })
      .pipe(
        map((view): Moves => ({ kind: 'found', view })),
        catchError(() => of<Moves>({ kind: 'failed' })),
      );
  }

  protected movesWords(view: Preview): string {
    return timelineWords(view.rows, this.when);
  }

  private fill(view: FitView): void {
    const answers: Record<string, PlateAnswer> = {};

    for (const one of view.plates) {
      answers[one.plate.run_id] = {
        parts: Object.fromEntries(one.parts.map((part) => [part.part_id, part.answer])),
        reason: one.reason,
        note: one.note ?? '',
      };
    }

    this.answers.set(answers);
    this.ready.set(
      Object.fromEntries(
        view.plates.map((one) => [one.plate.run_id, this.dayField(one.new_version_at)]),
      ),
    );
  }

  private newVersionAt(plate: FitPlate): string | null {
    const { day, time } = this.ready()[plate.plate.run_id]().value();
    const resolved = day && time ? resolveLocalTime(day, time) : null;

    return resolved?.exists ? resolved.instant : null;
  }

  private collect(): FitAnswers | null {
    const plates = this.openPlates().flatMap((one) => {
      const parts = one.parts.flatMap((part) => {
        const answer = this.answerOf(one, part.part_id);

        return answer ? [{ part_id: part.part_id, answer }] : [];
      });
      const doesNotFit = this.misfitParts(one).length > 0;

      return parts.length === 0
        ? []
        : [
            {
              run_id: one.plate.run_id,
              parts,
              reason: doesNotFit ? this.reasonOf(one) : null,
              note: this.noteOf(one).trim() || null,
              photo_id: one.photo_id,
              new_version_at: doesNotFit ? this.newVersionAt(one) : null,
            },
          ];
    });

    return plates.length === 0 ? null : { plates };
  }

  private leave(): void {
    this.isDirty.set(false);
    void this.router.navigateByUrl(plannerLinks.plan);
  }
}
