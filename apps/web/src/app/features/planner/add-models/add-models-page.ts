/** Quick wishes save independently. The detailed parts editor keeps the project route. */
import { Component, computed, inject, signal, viewChild, viewChildren } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { forkJoin, map, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { RequestKey } from '../../../core/api/idempotency';
import type { QueueItem } from '../../../core/api/quick-contracts';
import { createResource } from '../../../core/data/resource';
import { formatDuration } from '../../../core/format/duration';
import { formatGrams } from '../../../core/format/grams';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
import { Viewport } from '../../../core/shell/viewport';
import { Button } from '../../../shared/ui/button/button';
import { Chip } from '../../../shared/ui/button/chip';
import { EmptyState, LoadContent, LoadState, Note } from '../../../shared/ui/feedback';
import {
  SearchField,
  StepperField,
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';
import { ShowMore } from '../../../shared/ui/lists/show-more';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { protectChanges } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { plannerLinks } from '../data/planner-links';
import { ProjectChanges } from '../data/project-changes';
import { CalculateRun, type CalculationCause } from './calculate-run';
import { takenNote, type PiecesQuestion } from './older-pieces';
import { PartsChoice, type PartsDone, type PartsValue, freshParts } from './parts-choice';
import { QueueActions } from './queue-actions';

type ModelToAdd = components['schemas']['ModelToAdd'];
type ModelsToAdd = components['schemas']['ModelsToAdd'];
type ModelsAdded = components['schemas']['ModelsAdded'];
type NewProject = components['schemas']['NewProject'];
type Filter = components['schemas']['AddModelsFilter'];

const PAGE = 24;

const FILTERS: readonly { value: Filter; text: string; count: keyof ModelsToAdd }[] = [
  { value: 'all', text: 'All', count: 'all' },
  { value: 'has_estimate', text: 'Has an estimate', count: 'has_estimate' },
  { value: 'fits_filament', text: 'Fits filament on hand', count: 'fits_filament' },
];

interface Ticked {
  model: ModelToAdd;

  copies: number | null;
}

@Component({
  selector: 'app-planner-add-models-page',
  imports: [
    Button,
    CalculateRun,
    Chip,
    DemoMark,
    EmptyState,
    QueueActions,
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
    LoadContent,
    LoadState,
    Note,
    PartsChoice,
    RouterLink,
    SearchField,
    ShowMore,
    StepperField,
  ],
  templateUrl: './add-models-page.html',
  host: { class: 'block' },
})
export class AddModelsPage {
  private readonly api = inject(ApiClient);

  private readonly pending = inject(PendingSaves);

  private readonly toasts = inject(Toasts);

  private readonly changes = inject(ProjectChanges);

  private readonly router = inject(Router);

  protected readonly viewport = inject(Viewport);

  protected readonly planLink = plannerLinks.plan;

  protected readonly queueLink = plannerLinks.whatToPrint;

  protected readonly filters = FILTERS;

  protected readonly modelLink = plannerLinks.model;

  // --- The list ---

  protected readonly search = signal('');

  protected readonly filter = signal<Filter>('all');

  private readonly wanted = signal(PAGE);

  protected readonly list = createResource<
    { q: string; filter: Filter; limit: number },
    ModelsToAdd
  >({
    params: () => ({ q: this.search(), filter: this.filter(), limit: this.wanted() }),
    load: ({ q, filter, limit }) => {
      const pages = Array.from({ length: Math.ceil(limit / 200) }, (_, index) => {
        const offset = index * 200;
        return this.api.get('/api/v1/planner/add/models', {
          query: { q, filter, offset, limit: Math.min(200, limit - offset) },
        });
      });
      return forkJoin(pages).pipe(
        map((results) => ({
          ...results[0],
          items: results.flatMap((page) => page.items),
        })),
      );
    },
    keepPrevious: true,
  });

  // --- The choice ---

  /** In the order of ticking. Stays while the list is searched and filtered. */
  protected readonly ticked = signal<ReadonlyMap<string, Ticked>>(new Map());

  private readonly partsValues = signal<Readonly<Record<string, PartsValue>>>({});

  private readonly partsDone = new Map<string, PartsDone>();

  /** Which model with several parts is shown; null: the list. */
  protected readonly step = signal<number | null>(null);

  protected readonly several = computed(() =>
    [...this.ticked().values()].filter((one) => one.model.has_several_parts),
  );

  protected readonly current = computed(() => {
    const step = this.step();

    return step === null ? null : (this.several()[step]?.model ?? null);
  });

  protected readonly count = computed(() => this.ticked().size);

  protected readonly addText = computed(() => {
    const count = this.count();

    if (count === 0) {
      return 'Add models';
    }

    return count === 1 ? 'Add 1 model' : `Add ${count} models`;
  });

  protected readonly selection = computed(() => [...this.ticked().values()]);
  private readonly batch = viewChildren<QueueActions>('batch');
  protected readonly addedIds = signal<ReadonlySet<string>>(new Set());

  protected readonly allSaved = computed(
    () =>
      this.count() > 0 &&
      this.selection().every(({ model }) => this.addedIds().has(model.model_id)),
  );
  private readonly detailed = signal(false);

  protected readonly feedback = new SubmitFeedback({
    revision: this.ticked,
    validate: () => {
      if (!this.count()) {
        return [{ field: 'models', message: 'Choose a model.' }];
      }
      if (this.detailed() && this.count() > 200) {
        const message = 'Choose up to 200 models for details or add them to the queue.';
        return [{ field: 'models', message }];
      }
      return this.selection().flatMap(({ model, copies }, index) => {
        if (copies === null || !Number.isSafeInteger(copies) || copies < 1) {
          return [{ field: model.model_id, message: `Enter at least one set for ${model.name}.` }];
        }
        if (this.detailed() && copies > 99) {
          const message = 'Choose up to 99 sets for details or add them to the queue.';
          return [{ field: model.model_id, message }];
        }
        const conflict = this.batch()[index]?.feedback.message('sets');
        if (!this.detailed() && conflict) {
          return [{ field: model.model_id, message: conflict }];
        }
        return [];
      });
    },
    submit: async () => {
      if (this.detailed()) {
        this.next();
        return;
      }
      // Each request has its own outcome and Undo, including across search pages.
      for (const row of this.batch()) {
        if (!this.addedIds().has(row.request()!.model_id)) {
          await row.run('add');
        }
      }
    },
  });

  protected readonly isSaving = computed(() => this.feedback.busy() || this.saving());

  protected submit(details: boolean): void {
    this.detailed.set(details);
    void this.feedback.submit();
  }

  protected received(modelId: string, saved: QueueItem | undefined): void {
    this.addedIds.update((ids) => {
      const next = new Set(ids);
      if (saved && saved.state !== 'removed') {
        next.add(modelId);
      } else {
        next.delete(modelId);
      }
      return next;
    });
  }

  protected readonly stepText = computed(() =>
    (this.step() ?? 0) + 1 < this.several().length ? 'Next model' : this.addText(),
  );

  protected readonly stepLine = computed(() => {
    const model = this.current();

    return model
      ? `Model ${(this.step() ?? 0) + 1} of ${this.several().length} with parts: ${model.name}.`
      : '';
  });

  protected readonly initialParts = computed(() => {
    const model = this.current();

    if (!model) {
      return freshParts();
    }
    const sets = this.ticked().get(model.model_id)?.copies ?? 1;
    return this.partsValues()[model.model_id] ?? { ...freshParts(), sets };
  });

  // --- Sending ---

  private readonly partsChoice = viewChild(PartsChoice);

  private readonly calculation = viewChild(CalculateRun);

  private readonly key = new RequestKey();

  protected readonly saving = signal(false);

  protected readonly problem = signal<{ heading: string; body: string } | null>(null);

  protected readonly unanswered = signal<TrackedSave<ModelsAdded> | null>(null);

  /** Set once the models are added and there is no accepted plan yet. */
  protected readonly calculating = signal<CalculationCause | null>(null);

  constructor() {
    protectChanges(() =>
      this.count() && !this.allSaved() && !this.calculating()
        ? 'You haven’t added these models.'
        : null,
    );
  }

  protected choose(filter: Filter): void {
    this.filter.set(filter);
    this.wanted.set(PAGE);
  }

  protected find(text: string): void {
    this.search.set(text);
    this.wanted.set(PAGE);
  }

  protected showMore(): void {
    this.wanted.update((wanted) => wanted + PAGE);
  }

  protected toggle(model: ModelToAdd, isTicked: boolean): void {
    this.detailed.set(false);
    this.addedIds.update((ids) => {
      const next = new Set(ids);
      next.delete(model.model_id);
      return next;
    });
    this.problem.set(null);
    this.ticked.update((ticked) => {
      const next = new Map(ticked);

      if (isTicked) {
        next.set(model.model_id, { model, copies: 1 });
      } else {
        next.delete(model.model_id);
      }

      return next;
    });
  }

  protected setCopies(model: ModelToAdd, copies: number | null): void {
    this.detailed.set(false);
    this.ticked.update((ticked) => new Map(ticked).set(model.model_id, { model, copies }));
  }

  protected facts(model: ModelToAdd): string {
    const plates = model.plates === 1 ? '1 plate' : `${model.plates} plates`;
    const grams = model.grams === null ? 'Unknown grams' : `≈${formatGrams(model.grams, 3)}`;
    const time =
      model.duration_s === null ? 'unknown time' : `≈${formatDuration(model.duration_s)}`;

    return `${plates}, ${grams}, ${time}`;
  }

  /** What the owner can know about the filament, or why nothing is known. */
  protected fitsText(model: ModelToAdd): string {
    if (model.estimate_state === 'old') {
      return 'Old estimate, slice again';
    }

    if (model.estimate_state !== 'current') {
      return model.estimate_state === null ? 'No estimate' : 'Estimate not confirmed';
    }

    if (model.fits === 'fits') {
      return 'Fits filament on hand';
    }

    return model.fits === 'does_not_fit' ? 'Not enough filament' : 'Unknown whether it fits';
  }

  protected whyNot(model: ModelToAdd): string {
    return model.why_not === 'no_file' ? 'Needs a file' : 'Needs a plate';
  }

  private next(): void {
    this.problem.set(null);

    if (this.several().length > 0) {
      this.step.set(0);
    } else {
      void this.send();
    }
  }

  protected partsChosen(done: PartsDone): void {
    const model = this.current();

    if (!model) {
      return;
    }

    this.partsDone.set(model.model_id, done);
    this.remember(model.model_id, done.value);

    const step = (this.step() ?? 0) + 1;

    if (step < this.several().length) {
      this.step.set(step);
      // The same component shows the next model.
      queueMicrotask(() => this.partsChoice()?.focusTitle());
    } else {
      void this.send();
    }
  }

  protected backToList(value: PartsValue): void {
    const model = this.current();

    if (model) {
      this.remember(model.model_id, value);
    }

    this.problem.set(null);
    this.step.set(null);
  }

  protected async checkAgain(): Promise<void> {
    const save = this.unanswered();

    if (save) {
      await this.pending.lookUp(save);
    }
  }

  private remember(modelId: string, value: PartsValue): void {
    this.partsValues.update((values) => ({ ...values, [modelId]: value }));
  }

  private request(): NewProject[] {
    return [...this.ticked().values()].map(({ model, copies }) => {
      const chosen = model.has_several_parts ? this.partsDone.get(model.model_id) : undefined;

      return {
        model_id: model.model_id,
        sets: chosen?.value.sets ?? copies ?? 1,
        parts: chosen?.parts ?? [],
        printed_before: chosen?.answers ?? [],
        is_another_one: false,
      };
    });
  }

  private async send(): Promise<void> {
    if (this.saving() || this.unanswered()) {
      return;
    }

    const body = { models: this.request() };
    const save = this.pending.start<ModelsAdded>({
      // The same choice keeps its key, so sending it twice adds nothing the second time.
      key: this.key.keyFor(body),
      send: (idempotencyKey) => this.api.post('/api/v1/planner/projects', { body, idempotencyKey }),
      readSaved: (result) => of(result as unknown as ModelsAdded),
    });

    void save.ended.then((end) => this.settle(end));

    this.saving.set(true);
    this.problem.set(null);

    const end = await save.send();

    this.saving.set(false);

    if (!end) {
      this.unanswered.set(save);
      this.problem.set({
        heading: 'No answer. It may have worked.',
        body: 'Filamentry looks it up as soon as the server answers.',
      });
    }
  }

  private settle(end: SaveEnd<ModelsAdded>): void {
    this.unanswered.set(null);
    // The result is known, and the server never looks at this key again.
    this.key.reset();

    if (end.kind === 'done' || end.kind === 'removed') {
      this.added(end.kind === 'done' ? end.saved : null);
      return;
    }

    const { code, context, detail } = end.problem;
    const questions = context['questions'] as PiecesQuestion[] | undefined;

    this.problem.set({ heading: 'Nothing was added', body: detail });

    if (code === 'pieces_taken' || code === 'pieces_not_answered') {
      this.askAgain(code, questions ?? []);
    }
  }

  /** The questions come back with the new numbers (Q24.33). Nothing was made. */
  private askAgain(code: string, now: readonly PiecesQuestion[]): void {
    const taken = now[0]?.model_id ?? this.current()?.model_id;
    const index = this.several().findIndex((one) => one.model.model_id === taken);

    if (index >= 0) {
      this.step.set(index);
    }

    const before = this.current()
      ? (this.partsDone.get(this.current()!.model_id)?.questions ?? [])
      : [];

    if (code === 'pieces_taken') {
      this.problem.set(takenNote(before, now));
    }

    queueMicrotask(() => this.partsChoice()?.askAgain());
  }

  private added(answer: ModelsAdded | null): void {
    const count = this.count();
    const models = count === 1 ? '1 model' : `${count} models`;

    this.changes.changed();
    this.ticked.set(new Map());
    this.step.set(null);
    this.toasts.success(`${models} added`);

    if (answer && !answer.has_accepted_plan) {
      this.calculating.set('first_plan');
    } else {
      void this.router.navigateByUrl(plannerLinks.plan);
    }
  }
}
