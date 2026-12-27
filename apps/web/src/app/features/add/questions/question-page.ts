/** The questions about one file (B9 to B12, B33, B76, B84 to B88, B96, B98, B102, B104). */
import {
  Component,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
} from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { CloseShape } from '../../../shared/adding/close-shape';
import { NewPlate, PlatePart } from '../../../shared/adding/new-plate';
import { PartPerShape } from '../../../shared/adding/part-per-shape';
import { PlatePerFile } from '../../../shared/adding/plate-per-file';
import { ProjectQuestion } from '../../../shared/adding/project-question';
import { questionTitle } from '../../../shared/adding/question-words';
import { ShapeQuestion } from '../../../shared/adding/shape-question';
import { WhichPlate } from '../../../shared/adding/which-plate';
import { ChooseFigures } from '../../../shared/figures/choose-figures';
import { OutcomeBlock } from '../../../shared/figures/outcome-block';
import { SlicedAsNow } from '../../../shared/figures/sliced-as-now';
import type { components } from '../../../core/api/generated/api';
import { Note } from '../../../shared/ui/feedback';
import { protectChanges } from '../../../shared/ui/surface/leave-page';
import { Toasts } from '../../../shared/ui/toast';
import { DraftStore } from '../data/draft-store';
import { importLinks } from '../data/import-links';
import type { BelongsTo, ImportDraft, Question } from '../data/import-types';
import { ImportsApi } from '../data/imports-api';
import { AddToLibrary } from '../review/add-to-library';

type Schemas = components['schemas'];

type FileForPlate = Schemas['FileForPlateIn'];
type PlateCopies = Schemas['PlateCopiesIn'];

const WHILE_WAITING_MS = 30_000;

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

@Component({
  selector: 'app-question-page',
  imports: [
    ChooseFigures,
    CloseShape,
    NewPlate,
    Note,
    OutcomeBlock,
    PartPerShape,
    PlatePerFile,
    ProjectQuestion,
    RouterLink,
    ShapeQuestion,
    SlicedAsNow,
    WhichPlate,
  ],
  templateUrl: './question-page.html',
  host: { class: 'block' },
})
export class QuestionPage {
  readonly importId = input.required<string>();

  /** "A new model" was chosen: its name, tags and parts are on "Check and add". */
  readonly checkAsNew = output();

  private readonly api = inject(ImportsApi);

  private readonly client = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  private readonly adding = inject(AddToLibrary);

  protected readonly links = importLinks;

  private readonly stored = signal<DraftStore | null>(null);

  private readonly addKey = new RequestKey();

  private readonly discardKey = new RequestKey();

  protected readonly isAdding = signal(false);

  protected readonly addProblem = signal<ApiProblem | null>(null);

  /** The parts of the model a new plate is made for. */
  protected readonly modelParts = signal<readonly PlatePart[]>([]);

  protected readonly store = this.stored.asReadonly();

  protected readonly detail = computed(() => this.stored()?.detail() ?? null);

  protected readonly draft = computed(() => this.stored()?.draft() ?? {});

  protected readonly review = computed(() => this.detail()?.review ?? null);

  protected readonly questions = computed<readonly Question[]>(
    () => this.review()?.questions ?? [],
  );

  protected readonly placeQuestion = computed(
    () => this.questions().find((question) => ABOUT_THE_PLACE.has(question.code)) ?? null,
  );

  protected readonly isShapeQuestion = computed(() =>
    ['close_shape', 'same_shape'].includes(this.placeQuestion()?.code ?? ''),
  );

  protected readonly title = computed(() => {
    const code = this.detail()?.next_question?.code ?? this.questions()[0]?.code;

    return code ? questionTitle(code) : 'Check and add';
  });

  /** What was chosen, else what the server filled in beforehand. */
  protected readonly place = computed<BelongsTo | null>(
    () => this.draft().belongs_to ?? this.placeQuestion()?.suggested ?? null,
  );

  protected readonly isNewModel = computed(() => this.place()?.kind === 'new_model');

  protected readonly isProjectOpen = computed(
    () =>
      this.questions().some((question) => question.code === 'which_project') &&
      !this.draft().which_project,
  );

  protected readonly tickPlates = computed(() => this.platesOf('tick_sliced_as_now'));

  protected readonly figurePlates = computed(() => this.platesOf('keep_or_new_figures'));

  /** New plates of single sliced files, which each say what is on them. */
  protected readonly newPlateFiles = computed(() =>
    (this.draft().files ?? []).filter((file) => file.role === 'new_plate'),
  );

  protected readonly targetName = computed(() => {
    const modelId = this.place()?.model_id;
    const choices = this.questions().flatMap((question) => question.choices ?? []);

    return choices.find((choice) => choice.model_id === modelId)?.model_name ?? '';
  });

  protected readonly addWords = computed(() => {
    const kind = this.place()?.kind;
    const name = this.targetName();

    if (kind === 'new_model') {
      return 'Add as a new model';
    }

    if (this.isProjectOpen()) {
      return 'Add without an answer';
    }

    if (kind === 'new_revision') {
      return 'Add as a new revision';
    }

    if (kind === 'new_plate') {
      return 'Add as a new plate';
    }

    return name ? `Add to ${name}` : 'Add the file';
  });

  protected readonly canAdd = computed(() => {
    if (this.isAdding() || this.stored()?.hasUnsaved()) {
      return false;
    }

    return this.isNewModel() || this.isProjectOpen() || !!this.review()?.can_save;
  });

  protected readonly waitingFor = computed(() => {
    if (this.canAdd() || this.isAdding() || this.stored()?.hasUnsaved()) {
      return '';
    }

    const [first] = this.review()?.waiting_for ?? [];

    if (first === 'plate_contents') {
      return 'Say what is on the new plate.';
    }

    if (first === 'reading') {
      return 'A file that goes along is still being read.';
    }

    if (this.review()?.problem_code === 'model_archived') {
      return 'That model is archived. Choose another one.';
    }

    return first
      ? 'Choose an answer first.'
      : 'It can’t be added like this. Choose another answer.';
  });

  constructor() {
    this.openStore();
    this.keepFresh();
    this.loadParts();
    protectChanges(() => (this.stored()?.notSaved() ? 'Your last change isn’t saved.' : null));
  }

  protected change(changes: Partial<ImportDraft>): void {
    this.addProblem.set(null);
    this.store()?.change(changes, true);
  }

  protected choosePlace(belongsTo: BelongsTo): void {
    const isNew = belongsTo.kind === 'new_model';

    this.change({
      belongs_to: belongsTo,
      revision: isNew ? null : { ...this.draft().revision },
    });
  }

  protected setContents(contents: PlateCopies[]): void {
    const place = this.place();

    this.change({ belongs_to: { ...place, kind: 'new_plate', contents } });
  }

  protected setFileContents(changed: FileForPlate, contents: PlateCopies[]): void {
    this.change({
      files: (this.draft().files ?? []).map((file) =>
        file === changed ? { ...file, contents } : file,
      ),
    });
  }

  protected async add(): Promise<void> {
    const store = this.store();

    if (!store || !this.canAdd()) {
      return;
    }

    if (this.isNewModel()) {
      this.change({ belongs_to: { kind: 'new_model', contents: [] }, revision: null });

      if (await store.flush()) {
        this.checkAsNew.emit();
      }

      return;
    }

    if (this.isProjectOpen()) {
      this.change({ which_project: 'later' });
    }

    if (!(await store.flush())) {
      return;
    }

    const detail = store.detail()!;
    const review = detail.review;

    if (!review?.can_save) {
      return;
    }

    const request = { version: detail.version, outcomeKey: review.outcome_key };

    this.isAdding.set(true);

    try {
      await this.adding.add({
        importId: detail.id,
        name: detail.file_name,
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

    const { api, router, toasts } = this;
    const { id, file_name: name } = detail;

    try {
      await firstValueFrom(api.discard([id], this.discardKey.keyFor(id)));
    } catch (error) {
      toasts.error(`${name} isn’t discarded. ${ApiProblem.from(error).detail}`);
      return;
    }

    await router.navigateByUrl(importLinks.add);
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

  private keepFresh(): void {
    effect((onCleanup) => {
      const store = this.stored();
      const timer = setInterval(() => {
        if (store && !store.hasUnsaved() && !this.isAdding()) {
          store.load();
        }
      }, WHILE_WAITING_MS);

      onCleanup(() => clearInterval(timer));
    });
  }

  private loadParts(): void {
    const modelId = computed(() => this.place()?.model_id ?? null);

    effect((onCleanup) => {
      const id = modelId();

      this.modelParts.set([]);

      if (!id) {
        return;
      }

      const asked = untracked(() =>
        this.client.get('/api/v1/library/models/{model_id}', { path: { model_id: id } }),
      ).subscribe({
        next: (model) =>
          this.modelParts.set(
            model.parts.map((part) => ({ id: part.id, name: part.name ?? model.name })),
          ),
        // Without the parts only the new-plate question is missing; the server still asks for it.
        error: () => this.modelParts.set([]),
      });

      onCleanup(() => asked.unsubscribe());
    });
  }
}
