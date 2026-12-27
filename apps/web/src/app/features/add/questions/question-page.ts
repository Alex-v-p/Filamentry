/** The questions about one file (B9 to B12, B33, B76, B84 to B88, B96, B98, B102, B104). */
import {
  Component,
  computed,
  effect,
  inject,
  input,
  linkedSignal,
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
import { FoundModel, ModelSearch } from '../fields/model-search';
import { importLinks } from '../data/import-links';
import type { BelongsTo, ImportDraft, Question } from '../data/import-types';
import { ImportsApi } from '../data/imports-api';
import { Adding, AddToLibrary } from '../review/add-to-library';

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

/** Answers about the chosen place. The server drops them when the place changes. */
const ANSWERS = [
  'shapes',
  'files',
  'which_project',
  'shape_sliced',
  'use_new_figures',
  'keep_figures',
  'ticks',
] as const;

/** A question that stays on the page although the server no longer sends it. */
interface Kept {
  question: Question;
  plates: Schemas['PlateOutcomeOut'][];
}

@Component({
  selector: 'app-question-page',
  imports: [
    ChooseFigures,
    CloseShape,
    ModelSearch,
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

  /** The file was added or discarded meanwhile: the review page says so. */
  readonly closed = output();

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

  protected readonly isSearching = signal(false);

  private readonly searchedName = signal('');

  /** The last "Add", to send it again unchanged when no answer came. */
  private sent: Adding | null = null;

  /** The parts of the model a new plate is made for. */
  protected readonly modelParts = signal<readonly PlatePart[]>([]);

  protected readonly store = this.stored.asReadonly();

  protected readonly detail = computed(() => this.stored()?.detail() ?? null);

  protected readonly draft = computed(() => this.stored()?.draft() ?? {});

  protected readonly review = computed(() => this.detail()?.review ?? null);

  private readonly sentQuestions = computed<readonly Question[]>(
    () => this.review()?.questions ?? [],
  );

  private readonly sentPlace = computed(
    () => this.sentQuestions().find((question) => ABOUT_THE_PLACE.has(question.code)) ?? null,
  );

  /** The server asks for the place only until it has one; here it stays, to change the answer. */
  protected readonly placeQuestion = linkedSignal<
    { importId: string; question: Question | null; isAnswered: boolean },
    Question | null
  >({
    source: () => ({
      importId: this.importId(),
      question: this.sentPlace(),
      isAnswered: !!this.draft().belongs_to,
    }),
    computation: (now, previous) => {
      const isSameFile = previous?.source.importId === now.importId;

      return now.question ?? (now.isAnswered && isSameFile ? previous.value : null);
    },
  });

  /** While a new plate lacks its contents the server refuses the review, without questions. */
  private readonly keptPerFile = linkedSignal<
    { importId: string; kept: Kept | null; isMissing: boolean },
    Kept | null
  >({
    source: () => {
      const question = this.sentQuestions().find((one) => one.code === 'plate_per_file');

      return {
        importId: this.importId(),
        kept: question ? { question, plates: this.review()!.plates } : null,
        isMissing: (this.draft().files ?? []).some((file) => file.role === 'new_plate'),
      };
    },
    computation: (now, previous) => {
      const isSameFile = previous?.source.importId === now.importId;

      return now.kept ?? (now.isMissing && isSameFile ? previous.value : null);
    },
  });

  /** The questions under the one about the place. */
  protected readonly questions = computed<readonly Question[]>(() => {
    const sent = this.sentQuestions();
    const kept = this.keptPerFile();
    const isRefused = this.review()?.problem_code === 'plate_contents_needed';

    return kept && isRefused ? [...sent, kept.question] : sent;
  });

  /** After a reload there is no kept question: dropping the new plates brings it back. */
  protected readonly canChooseFilesAgain = computed(
    () =>
      this.review()?.problem_code === 'plate_contents_needed' &&
      !this.keptPerFile() &&
      this.newPlateFiles().length > 0,
  );

  protected readonly platesForFiles = computed(
    () => this.keptPerFile()?.plates ?? this.review()?.plates ?? [],
  );

  protected readonly isShapeQuestion = computed(() =>
    ['close_shape', 'same_shape'].includes(this.placeQuestion()?.code ?? ''),
  );

  protected readonly title = computed(() => {
    const code =
      this.detail()?.next_question?.code ?? this.placeQuestion()?.code ?? this.questions()[0]?.code;

    return code ? questionTitle(code) : 'Check and add';
  });

  /** What was chosen, else what the server filled in beforehand. */
  protected readonly place = computed<BelongsTo | null>(
    () => this.draft().belongs_to ?? this.placeQuestion()?.suggested ?? null,
  );

  /** Nothing in the library looks like it: there is no place to ask about. */
  private readonly isNewByDefault = computed(() => {
    const review = this.review();
    // These are only asked about a model that is there.
    const isAboutAModel = this.questions().some((question) =>
      ['which_project', 'shape_sliced'].includes(question.code),
    );

    return (
      !!review &&
      !review.problem_code &&
      !this.draft().belongs_to &&
      !this.placeQuestion() &&
      !isAboutAModel
    );
  });

  protected readonly isNewModel = computed(
    () => this.isNewByDefault() || this.place()?.kind === 'new_model',
  );

  /** The shown place is only the server's proposal: "Add" confirms it. */
  private readonly isSuggestionOnly = computed(
    () => !this.draft().belongs_to && !!this.sentPlace()?.suggested,
  );

  protected readonly offersNewPlate = computed(() => (this.detail()?.found?.plates ?? 1) <= 1);

  protected readonly offersNewPlatePerFile = computed(() => {
    const hasSeveralParts = (this.review()?.parts.length ?? 0) > 1 && !this.draft().one_part;

    return !(this.isNewModel() && hasSeveralParts);
  });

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

  private readonly choices = computed(() => this.placeQuestion()?.choices ?? []);

  protected readonly targetName = computed(() => {
    const modelId = this.place()?.model_id;
    const known = this.choices().find((choice) => choice.model_id === modelId);

    return known?.model_name ?? (modelId ? this.searchedName() : '');
  });

  /** A model found by its name has no radio among the choices, so it is named in words. */
  protected readonly foundModel = computed(() => {
    const modelId = this.place()?.model_id;
    const isAmongChoices = this.choices().some((choice) => choice.model_id === modelId);

    return modelId && !isAmongChoices ? this.targetName() : '';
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

    const review = this.review();

    if (this.isNewModel() || this.isProjectOpen()) {
      return true;
    }

    // The proposed place is all that is missing.
    if (this.isSuggestionOnly() && review?.waiting_for.every((one) => one === 'answer')) {
      return !review.problem_code;
    }

    return !!review?.can_save;
  });

  protected readonly waitingFor = computed(() => {
    if (this.canAdd() || this.isAdding() || this.stored()?.hasUnsaved()) {
      return '';
    }

    const [first] = this.review()?.waiting_for ?? [];
    const isRefused = this.review()?.problem_code === 'plate_contents_needed';

    if (first === 'plate_contents' || isRefused) {
      return 'Say what is on the new plate.';
    }

    if (first === 'parts') {
      return 'Check the parts first.';
    }

    if (first === 'plate') {
      return 'Choose the plate first.';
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
    this.leaveWhenNothingToAsk();
    protectChanges(() => (this.stored()?.notSaved() ? 'Your last change isn’t saved.' : null));
  }

  protected change(changes: Partial<ImportDraft>): void {
    this.addProblem.set(null);
    this.store()?.change(changes, true);
  }

  /**
   * The server compares a tick with the plate of the chosen place, so a tick under a proposed
   * place chooses that place too.
   */
  protected tick(ticks: string[]): void {
    const confirmed = this.isSuggestionOnly()
      ? { ...this.answersGiven(), belongs_to: this.place() }
      : {};

    this.change({ ...confirmed, ticks });
  }

  protected choosePlace(belongsTo: BelongsTo): void {
    const isNew = belongsTo.kind === 'new_model';

    this.isSearching.set(false);
    this.change({
      belongs_to: belongsTo,
      revision: isNew ? null : { ...this.draft().revision },
    });
  }

  protected chooseModel(model: FoundModel): void {
    const found = this.detail()?.found?.kind;
    let kind: BelongsTo['kind'] = 'whole_model';

    if (found === 'gcode' || found === 'sliced_export') {
      kind = 'project';
    } else if (found === 'project' || found === 'plain_mesh') {
      kind = 'new_revision';
    }

    this.searchedName.set(model.name);
    this.choosePlace({ kind, model_id: model.id, contents: [] });
  }

  protected fileNameOf(file: FileForPlate): string {
    const detail = this.detail();
    const known = detail?.goes_with.find((one) => one.id === file.import_id) ?? detail;
    const name = known?.file_name ?? '';

    return file.sliced_plate ? `${name}, plate ${file.sliced_plate}` : name;
  }

  protected setContents(contents: PlateCopies[]): void {
    const place = this.place();

    this.change({ belongs_to: { ...place, kind: 'new_plate', contents } });
  }

  protected chooseFilesAgain(): void {
    const files = this.draft().files ?? [];

    this.change({ files: files.filter((file) => file.role !== 'new_plate') });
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

    if (this.isNewByDefault()) {
      this.checkAsNew.emit();
      return;
    }

    if (this.isNewModel()) {
      this.change({ belongs_to: { kind: 'new_model', contents: [] }, revision: null });

      if (await store.flush()) {
        this.checkAsNew.emit();
      }

      return;
    }

    const changes: Partial<ImportDraft> = this.isSuggestionOnly()
      ? { ...this.answersGiven(), belongs_to: this.place() }
      : {};

    if (this.isProjectOpen()) {
      changes.which_project = 'later';
    }

    if (Object.keys(changes).length > 0) {
      this.change(changes);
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

    await this.send(
      {
        importId: detail.id,
        name: detail.file_name,
        ...request,
        key: this.addKey.keyFor(request),
      },
      store,
    );
  }

  /** The same request with the same key: it answers "added" when the first one arrived. */
  protected async checkAgain(): Promise<void> {
    const store = this.store();

    if (store && this.sent && !this.isAdding()) {
      await this.send(this.sent, store);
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

  private async send(adding: Adding, store: DraftStore): Promise<void> {
    this.sent = adding;
    this.isAdding.set(true);
    this.addProblem.set(null);

    try {
      await this.adding.add(adding);
    } catch (error) {
      this.addFailed(ApiProblem.from(error), store);
    } finally {
      this.isAdding.set(false);
    }
  }

  private answersGiven(): Partial<ImportDraft> {
    const draft = this.draft();
    const isCleared = !!this.review()?.ticks_cleared;
    const given = ANSWERS.filter((field) => {
      const answer = draft[field];
      const isEmpty = Array.isArray(answer) ? answer.length === 0 : !answer;

      return !isEmpty && !(isCleared && field === 'ticks');
    });

    return Object.fromEntries(given.map((field) => [field, draft[field]]));
  }

  private leaveWhenNothingToAsk(): void {
    effect(() => {
      const detail = this.detail();

      if (!detail || this.isAdding() || this.stored()?.hasUnsaved()) {
        return;
      }

      if (detail.status === 'added' || detail.status === 'discarded') {
        untracked(() => this.closed.emit());
      } else if (!detail.next_question && this.isNewByDefault()) {
        untracked(() => this.checkAsNew.emit());
      }
    });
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
