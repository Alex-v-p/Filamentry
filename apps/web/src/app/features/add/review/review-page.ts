/** Check and add (B3, B82, B94, B28, B78) and the questions about one file. */
import { Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { randomId } from '../../../core/api/random-id';
import { formatFileSize } from '../../../shared/adding/file-size';
import { PartPerShape } from '../../../shared/adding/part-per-shape';
import { PlatePerFile } from '../../../shared/adding/plate-per-file';
import { ProjectQuestion } from '../../../shared/adding/project-question';
import { questionTitle } from '../../../shared/adding/question-words';
import { WhichPlate } from '../../../shared/adding/which-plate';
import { ChooseFigures } from '../../../shared/figures/choose-figures';
import { OutcomeBlock } from '../../../shared/figures/outcome-block';
import { SlicedAsNow } from '../../../shared/figures/sliced-as-now';
import { Note } from '../../../shared/ui/feedback';
import { protectChanges } from '../../../shared/ui/surface/leave-page';
import { Toasts } from '../../../shared/ui/toast';
import { ModelSearch, FoundModel } from '../fields/model-search';
import { TagPicker } from '../fields/tag-picker';
import { DraftStore } from '../data/draft-store';
import { importLinks } from '../data/import-links';
import type { BelongsTo, ImportDetail, ImportDraft, Question } from '../data/import-types';
import { ImportsApi } from '../data/imports-api';
import { reasonFor } from '../text/reason-words';
import { isBeingRead } from '../text/status-words';
import { AddToLibrary } from './add-to-library';
import { PartsBlock } from './parts-block';

const WHILE_READING_MS = 2_000;

const OTHERWISE_MS = 30_000;

type TextField = 'name' | 'collection' | 'creator' | 'licence' | 'source_url' | 'description';

/** The questions that say where the file belongs. */
const ABOUT_THE_PLACE = new Set([
  'same_file',
  'same_project',
  'same_shape',
  'close_shape',
  'shape_for_model',
  'which_plate',
  'saved_link',
  'which_model',
]);

const UNITS = [
  { value: 'mm', words: 'Millimetres' },
  { value: 'inch', words: 'Inches' },
  { value: 'm', words: 'Metres' },
] as const;

@Component({
  selector: 'app-review-page',
  imports: [
    ChooseFigures,
    ModelSearch,
    Note,
    OutcomeBlock,
    PartPerShape,
    PartsBlock,
    PlatePerFile,
    ProjectQuestion,
    RouterLink,
    SlicedAsNow,
    TagPicker,
    WhichPlate,
  ],
  templateUrl: './review-page.html',
  host: {
    class: 'block',
    '(document:dragover)': 'onDragOver($event)',
    '(document:drop)': 'onDrop($event)',
  },
})
export class ReviewPage {
  /** From the address. */
  readonly importId = input.required<string>();

  private readonly api = inject(ImportsApi);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  private readonly adding = inject(AddToLibrary);

  protected readonly links = importLinks;

  protected readonly units = UNITS;

  protected readonly fileSize = formatFileSize;

  private readonly stored = signal<DraftStore | null>(null);

  private readonly addKey = new RequestKey();

  private readonly discardKey = new RequestKey();

  protected readonly isAdding = signal(false);

  /** Why the last "Add" didn't happen. */
  protected readonly addProblem = signal<ApiProblem | null>(null);

  protected readonly isSearching = signal(false);

  private readonly chosenName = signal('');

  protected readonly store = this.stored.asReadonly();

  protected readonly detail = computed(() => this.stored()?.detail() ?? null);

  protected readonly draft = computed(() => this.stored()?.draft() ?? {});

  protected readonly review = computed(() => this.detail()?.review ?? null);

  protected readonly isReading = computed(() => {
    const detail = this.detail();

    return !!detail && isBeingRead(detail.status);
  });

  protected readonly reason = computed(() => {
    const detail = this.detail();

    return detail?.status === 'not_read' ? reasonFor(detail.reason_code, detail) : null;
  });

  protected readonly isNewModel = computed(() => {
    const kind = this.draft().belongs_to?.kind;

    return !kind || kind === 'new_model';
  });

  protected readonly placeQuestion = computed(
    () => this.questions().find((question) => ABOUT_THE_PLACE.has(question.code)) ?? null,
  );

  protected readonly questions = computed<readonly Question[]>(
    () => this.review()?.questions ?? [],
  );

  protected readonly tickPlates = computed(() => this.platesOf('tick_sliced_as_now'));

  protected readonly figurePlates = computed(() => this.platesOf('keep_or_new_figures'));

  protected readonly newName = computed(() => {
    const detail = this.detail();

    return (this.draft().name ?? detail?.filled_in.name ?? '') || (detail?.file_name ?? '');
  });

  protected readonly targetName = computed(() => {
    const modelId = this.draft().belongs_to?.model_id;
    const choices = this.questions().flatMap((question) => question.choices ?? []);
    const known = choices.find((choice) => choice.model_id === modelId);

    return known?.model_name ?? this.chosenName();
  });

  protected readonly addWords = computed(() => {
    if (this.reason()) {
      return 'Add without a shape';
    }

    if (this.isNewModel()) {
      return 'Add to library';
    }

    return this.targetName() ? `Add to ${this.targetName()}` : 'Add to the model';
  });

  protected readonly canAdd = computed(
    () =>
      !!this.review()?.can_save &&
      !this.isAdding() &&
      !this.stored()?.hasUnsaved() &&
      !this.isReading(),
  );

  /** Why the main button is off, in words. */
  protected readonly waitingFor = computed(() => {
    const review = this.review();

    if (!review || review.can_save) {
      return '';
    }

    const [first] = review.waiting_for;
    const words = {
      reading: 'A file that goes along is still being read.',
      answer: 'Answer the question first.',
      parts: 'Check the parts first.',
      plate: 'Choose the plate first.',
      plate_contents: 'Say what is on the new plate. That comes later: choose another answer.',
      nothing_to_add: 'There is nothing to add this way.',
    };

    if (first) {
      return words[first];
    }

    return review.problem_code === 'model_archived'
      ? 'That model is archived. Choose another one.'
      : 'It can’t be added like this. Choose another answer.';
  });

  protected readonly canAddSliced = computed(() => {
    const kind = this.detail()?.found?.kind;
    const lacksGrams = this.review()?.plates.some((plate) => !plate.after?.total_grams);

    return (kind === 'plain_mesh' || kind === 'project') && !!lacksGrams;
  });

  constructor() {
    this.openStore();
    this.keepFresh();
    protectChanges(() => (this.stored()?.notSaved() ? 'Your last change isn’t saved.' : null));
  }

  protected titleOf(question: Question): string {
    return questionTitle(question.code);
  }

  protected valueOf(detail: ImportDetail, field: TextField): string {
    return this.draft()[field] ?? detail.filled_in[field] ?? '';
  }

  protected type(field: TextField, event: Event): void {
    this.store()?.change({ [field]: (event.target as HTMLInputElement).value });
  }

  protected change(changes: Partial<ImportDraft>): void {
    this.addProblem.set(null);
    this.store()?.change(changes, true);
  }

  protected leaveField(): void {
    void this.store()?.flush();
  }

  /** A model that is there gets "Use this one from now on", which the owner can untick. */
  protected choosePlace(belongsTo: BelongsTo): void {
    const isNew = belongsTo.kind === 'new_model';

    this.isSearching.set(false);
    this.change({
      belongs_to: belongsTo,
      revision: isNew ? null : { use_now: this.draft().revision?.use_now ?? true },
    });
  }

  protected chooseModel(model: FoundModel): void {
    const kind = this.detail()?.found?.kind;
    let place: BelongsTo['kind'] = 'whole_model';

    if (kind === 'gcode' || kind === 'sliced_export') {
      place = 'project';
    } else if (kind === 'project' || kind === 'plain_mesh') {
      place = 'new_revision';
    }

    this.chosenName.set(model.name);
    this.choosePlace({ kind: place, model_id: model.id, contents: [] });
  }

  protected setUseNow(useNow: boolean): void {
    this.change({ revision: { ...this.draft().revision, use_now: useNow } });
  }

  protected leaveOut(fileId: string): void {
    this.change({ left_out_files: [...(this.draft().left_out_files ?? []), fileId] });
  }

  protected async add(): Promise<void> {
    const store = this.store();

    if (!store || !this.canAdd() || !(await store.flush())) {
      return;
    }

    const detail = store.detail()!;
    const review = detail.review;

    if (!review?.can_save) {
      return;
    }

    const request = { version: detail.version, outcomeKey: review.outcome_key };

    this.isAdding.set(true);
    this.addProblem.set(null);

    try {
      await this.adding.add({
        importId: detail.id,
        name: this.isNewModel() ? this.newName() : detail.file_name,
        ...request,
        key: this.addKey.keyFor(request),
      });
    } catch (error) {
      this.addFailed(ApiProblem.from(error), store);
    } finally {
      this.isAdding.set(false);
    }
  }

  protected async discard(): Promise<void> {
    const detail = this.detail();

    if (!detail) {
      return;
    }

    try {
      await firstValueFrom(this.api.discard([detail.id], this.discardKey.keyFor(detail.id)));
    } catch (error) {
      this.toasts.error(`${detail.file_name} isn’t discarded. ${ApiProblem.from(error).detail}`);
      return;
    }

    const { api, router, toasts } = this;
    const { id, file_name: name } = detail;

    await router.navigateByUrl(this.links.add);
    toasts.success(`${name} was discarded`, {
      action: {
        label: 'Undo',
        run: async () => {
          try {
            await firstValueFrom(api.putBack([id], new RequestKey().keyFor(id)));
            await router.navigateByUrl(importLinks.review(id));
          } catch (error) {
            toasts.error(`${name} isn’t back. ${ApiProblem.from(error).detail}`);
          }
        },
      },
    });
  }

  protected async readAgain(): Promise<void> {
    const store = this.store();

    if (!store) {
      return;
    }

    try {
      store.set(await firstValueFrom(this.api.readAgain(this.importId(), randomId())));
    } catch (error) {
      store.say(`It isn’t being read again. ${ApiProblem.from(error).detail}`);
    }
  }

  protected onDragOver(event: DragEvent): void {
    if (event.dataTransfer?.types.includes('Files')) {
      // Without this the browser opens the file and leaves the app.
      event.preventDefault();
    }
  }

  protected onDrop(event: DragEvent): void {
    if (!event.dataTransfer?.types.includes('Files')) {
      return;
    }

    event.preventDefault();

    const files = Array.from(event.dataTransfer.files);
    const [first] = files;

    if (this.canAddSliced() && files.length === 1 && first.name.toLowerCase().endsWith('.gcode')) {
      void this.addSliced(first);
    } else {
      this.toasts.error('Only one .gcode can be added here. Nothing was added.');
    }
  }

  protected chooseSliced(event: Event): void {
    const field = event.target as HTMLInputElement;
    const [file] = Array.from(field.files ?? []);

    field.value = '';

    if (file) {
      void this.addSliced(file);
    }
  }

  private async addSliced(file: File): Promise<void> {
    const store = this.store();

    if (!store || !(await store.flush())) {
      store?.say(`${file.name} wasn’t added. Your last change isn’t saved yet.`);
      return;
    }

    try {
      store.set(
        await firstValueFrom(this.api.addSliced(this.importId(), file, randomId())),
      );
    } catch (error) {
      store.say(`${file.name} wasn’t added. ${ApiProblem.from(error).detail}`);
    }
  }

  private platesOf(code: Question['code']): string[] {
    return this.questions().find((question) => question.code === code)?.plates ?? [];
  }

  private addFailed(problem: ApiProblem, store: DraftStore): void {
    if (problem.code === 'outcome_changed' || problem.code === 'changed_elsewhere') {
      this.addKey.reset();
      store.say('This changed while you were looking. Check the choices again. Nothing was added.');
      store.load();
      return;
    }

    this.addProblem.set(problem);

    if (!problem.isConnectionProblem) {
      this.addKey.reset();
      store.load();
    }
  }

  private openStore(): void {
    effect((onCleanup) => {
      const importId = this.importId();
      const store = untracked(() => new DraftStore(this.api, importId));

      this.stored.set(store);
      onCleanup(() => store.destroy());
    });
  }

  /** While it is being read the answer is fetched again, else now and then. */
  private keepFresh(): void {
    const isReading = computed(() => {
      const detail = this.detail();

      return (
        !!detail &&
        (isBeingRead(detail.status) ||
          (detail.goes_with ?? []).some((one) => isBeingRead(one.status)))
      );
    });

    effect((onCleanup) => {
      const store = this.stored();
      const timer = setInterval(
        () => {
          if (store && !store.hasUnsaved() && !this.isAdding()) {
            store.load();
          }
        },
        isReading() ? WHILE_READING_MS : OTHERWISE_MS,
      );

      onCleanup(() => clearInterval(timer));
    });
  }
}
