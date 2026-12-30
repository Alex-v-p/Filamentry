/** Check and add (B3, B82, B94, B28, B78) and the questions about one file. */
import {
  Component,
  computed,
  effect,
  inject,
  input,
  linkedSignal,
  signal,
  untracked,
} from '@angular/core';
import { focusAfterRefusal } from '../fields/focus-answer';
import { Router, RouterLink } from '@angular/router';
import { firstValueFrom, tap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { randomId } from '../../../core/api/random-id';
import { createResource } from '../../../core/data/resource';
import { formatFileSize } from '../../../shared/adding/file-size';
import { NewPlate, PlatePart } from '../../../shared/adding/new-plate';
import { PartPerShape } from '../../../shared/adding/part-per-shape';
import { PlatePerFile } from '../../../shared/adding/plate-per-file';
import { ProjectQuestion } from '../../../shared/adding/project-question';
import { UploadItem, UploadQueue } from '../../../shared/adding/upload-queue';
import { WhichPlate } from '../../../shared/adding/which-plate';
import { ChooseFigures } from '../../../shared/figures/choose-figures';
import { OutcomeBlock } from '../../../shared/figures/outcome-block';
import { FiguresPlan } from '../../models/plates/figures-plan';
import { SlicedAsNow } from '../../../shared/figures/sliced-as-now';
import { Note } from '../../../shared/ui/feedback';
import { protectChanges } from '../../../shared/ui/surface/leave-page';
import { Toasts } from '../../../shared/ui/toast';
import { ModelSearch, FoundModel } from '../fields/model-search';
import { TagPicker } from '../fields/tag-picker';
import { answersGiven, placeKey, plateFileName } from '../data/draft-answers';
import { DraftStore } from '../data/draft-store';
import { importLinks } from '../data/import-links';
import type {
  BelongsTo,
  ImportDetail,
  ImportDraft,
  ModelDetail,
  Question,
  Review,
} from '../data/import-types';
import { ImportsApi } from '../data/imports-api';
import { reasonFor } from '../text/reason-words';
import { isBeingRead } from '../text/status-words';
import { AddToLibrary } from './add-to-library';
import { partChosenTwice, withAllParts } from './shape-choices';

type FileForPlate = components['schemas']['FileForPlateIn'];

type PlateCopies = components['schemas']['PlateCopiesIn'];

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

const FIELD_WORDS: Partial<Record<keyof ImportDraft, string>> = {
  name: 'Name',
  collection: 'Collection',
  creator: 'Maker',
  licence: 'Licence',
  source_url: 'Source link',
  description: 'Description',
  tags: 'Tags',
  belongs_to: 'Where it belongs',
  parts: 'Parts',
};

/** Why the answers in the draft are refused, by the code of the API. */
const PROBLEM_WORDS: Record<string, string> = {
  model_archived: 'That model is archived. Choose another one.',
  model_gone: 'That model is gone. Choose another one.',
  part_chosen_twice: 'One part is chosen twice. Choose another one for one of the shapes.',
  part_gone: 'One of these parts is gone. Choose again.',
  part_archived: 'One of these parts is archived. Choose again.',
  plate_gone: 'That plate is gone. Choose again.',
  plate_contents_needed: 'Say what is on the new plate.',
  revision_gone: 'That revision is gone. Choose again.',
  revision_deleted: 'That revision was deleted. Choose again.',
  revision_archived: 'That revision is archived. Choose again.',
};

@Component({
  selector: 'app-review-page',
  imports: [
    ChooseFigures,
    ModelSearch,
    NewPlate,
    Note,
    OutcomeBlock,
    FiguresPlan,
    PartPerShape,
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

  private readonly client = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly toasts = inject(Toasts);

  private readonly adding = inject(AddToLibrary);

  protected readonly links = importLinks;

  protected readonly fileSize = formatFileSize;

  private readonly stored = signal<DraftStore | null>(null);

  private readonly addKey = new RequestKey();

  private readonly discardKey = new RequestKey();

  private readonly focusAnswer = focusAfterRefusal();
  protected readonly isAdding = signal(false);

  /** Why the last "Add" didn't happen. */
  protected readonly addProblem = signal<ApiProblem | null>(null);

  protected readonly isSearching = signal(false);

  private readonly chosenName = signal('');

  private readonly sliced = signal<UploadQueue<ImportDetail> | null>(null);

  protected readonly store = this.stored.asReadonly();

  protected readonly detail = computed(() => this.stored()?.detail() ?? null);

  protected readonly draft = computed(() => this.stored()?.draft() ?? {});

  protected readonly review = computed(() => this.detail()?.review ?? null);

  /**
   * The place the review was worked out for: the chosen one, else the server's proposal. Accepting
   * the proposal is no other place.
   */
  private readonly placeOfReview = computed(() => {
    const chosen = this.detail()?.draft.belongs_to;
    const question = this.review()?.questions.find((one) => ABOUT_THE_PLACE.has(one.code));

    return placeKey(chosen ?? question?.suggested);
  });

  /** The last review that wasn't refused, so the answers can still be corrected. */
  private readonly lastGoodReview = linkedSignal<
    { place: string; review: Review | null },
    Review | null
  >({
    source: () => ({
      place: `${this.importId()} ${this.placeOfReview()}`,
      review: this.review(),
    }),
    computation: ({ place, review }, previous) => {
      if (review && !review.problem_code) {
        return review;
      }

      return previous?.source.place === place ? previous.value : null;
    },
  });

  /**
   * What the questions are drawn from. A refused review has none of its own, except the one about
   * the place while that isn't answered.
   */
  protected readonly asked = computed(() => {
    const review = this.review();
    // Read every time, or a good review is never remembered.
    const lastGood = this.lastGoodReview();

    if (!review?.problem_code || !lastGood) {
      return review;
    }

    const place = review.questions.filter((question) => ABOUT_THE_PLACE.has(question.code));
    const others = lastGood.questions.filter((question) => !ABOUT_THE_PLACE.has(question.code));

    return { ...lastGood, questions: [...place, ...others] };
  });

  protected readonly questions = computed<readonly Question[]>(() => {
    const model = this.model();

    return (this.asked()?.questions ?? []).map((question) =>
      question.code === 'which_part' ? withAllParts(question, model) : question,
    );
  });

  /** It stays on the page once answered, so that the answer can be seen and changed. */
  protected readonly placeQuestion = linkedSignal<
    { importId: string; question: Question | null },
    Question | null
  >({
    source: () => ({
      importId: this.importId(),
      question: this.questions().find((question) => ABOUT_THE_PLACE.has(question.code)) ?? null,
    }),
    computation: ({ importId, question }, previous) => {
      if (question) {
        return question;
      }

      return previous?.source.importId === importId ? previous.value : null;
    },
  });

  /** The model the file goes to, chosen or suggested: its name and its parts. */
  private readonly modelId = computed(() => {
    const chosen = this.draft().belongs_to;
    const suggested = this.review()?.questions.find((question) => question.suggested)?.suggested;

    return (chosen ?? suggested)?.model_id ?? null;
  });

  private readonly modelResource = createResource<string, ModelDetail>({
    params: () => this.modelId() ?? undefined,
    load: (modelId) =>
      this.client.get('/api/v1/library/models/{model_id}', { path: { model_id: modelId } }),
  });

  private readonly model = computed(() => {
    const model = this.modelResource.data() ?? null;

    return model?.id === this.modelId() ? model : null;
  });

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

  protected readonly plateParts = computed<PlatePart[]>(() => {
    const model = this.model();

    return (model?.parts ?? []).map((part) => ({ id: part.id, name: part.name ?? model!.name }));
  });

  /** New plates of single sliced files, which each say what is on them. */
  protected readonly newPlateFiles = computed(() =>
    (this.draft().files ?? []).filter((file) => file.role === 'new_plate'),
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
    const known = this.placeQuestion()?.choices?.concat(choices) ?? choices;

    return (
      this.model()?.name ??
      known.find((choice) => choice.model_id === modelId)?.model_name ??
      this.chosenName()
    );
  });

  /** The model, and the part when one was chosen. */
  protected readonly targetWords = computed(() => {
    const partId = this.draft().belongs_to?.part_id;
    const part = this.model()?.parts.find((one) => one.id === partId);
    const name = this.targetName() || 'the model you chose';

    return part?.name ? `${name}, ${part.name}` : name;
  });

  /** "Use this one from now on" as the server's outcome has it, until the owner clicks it. */
  protected readonly usesNewRevision = computed(
    () =>
      this.draft().revision?.use_now ??
      (this.review()?.revisions ?? []).every((revision) => revision.is_in_use),
  );

  protected readonly problemWords = computed(() => {
    const code = this.review()?.problem_code;

    if (!code) {
      return '';
    }

    if (code === 'part_chosen_twice') {
      const question = this.asked()?.questions.find((one) => one.code === 'which_part');
      const name = partChosenTwice(question, this.draft().shapes, this.model());

      if (name) {
        return `${name} is chosen twice.`;
      }
    }

    return PROBLEM_WORDS[code] ?? 'It can’t be added like this. Choose another answer.';
  });

  protected readonly conflictWords = computed(() =>
    (this.stored()?.conflicts() ?? []).map((field) => FIELD_WORDS[field] ?? 'A choice').join(', '),
  );

  /** The .gcode that is on its way, or that didn't get there. */
  protected readonly slicedUpload = computed(
    () =>
      this.sliced()
        ?.items()
        .find((item) => item.state !== 'done') ?? null,
  );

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
      (!!this.review()?.can_save || !!this.stored()?.hasUnsaved()) &&
      !this.isAdding() &&
      !this.sliced()?.isSending() &&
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
      plate_contents: 'Say what is on the new plate.',
      nothing_to_add: 'There is nothing to add this way.',
    };

    if (first) {
      return words[first];
    }

    return this.problemWords() || 'It can’t be added like this. Choose another answer.';
  });

  /** As saved on the page for parts, else as the file proposes them. */
  protected readonly partNames = computed(() => {
    const saved = this.draft().parts ?? [];

    return (saved.length > 0 ? saved : (this.review()?.parts ?? [])).map((part) => part.name);
  });

  /** A new model with several parts is named and added after its parts are checked (D10, Q2). */
  protected readonly hasPartsStep = computed(
    () => this.isNewModel() && (this.review()?.parts?.length ?? 0) > 1 && !this.draft().one_part,
  );

  protected readonly canAddSliced = computed(() => {
    const kind = this.detail()?.found?.kind;
    const lacksGrams = this.review()?.plates.some((plate) => !plate.after?.total_grams);

    return (kind === 'plain_mesh' || kind === 'project') && !!lacksGrams;
  });

  constructor() {
    this.openStore();
    this.keepFresh();
    protectChanges(() => this.whatIsLost());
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

  /** "Use this one from now on" was about the place before, so it starts again. */
  protected choosePlace(belongsTo: BelongsTo): void {
    const isProposal =
      !this.draft().belongs_to && placeKey(belongsTo) === placeKey(this.placeQuestion()?.suggested);
    // The answers below the question were given for the proposed place, so they stay.
    const answers = isProposal ? answersGiven(this.draft(), !!this.review()?.ticks_cleared) : {};

    this.isSearching.set(false);
    this.change({ ...answers, belongs_to: belongsTo, revision: null });
  }

  protected setContents(contents: PlateCopies[]): void {
    this.change({ belongs_to: { ...this.draft().belongs_to!, contents } });
  }

  protected setFileContents(changed: FileForPlate, contents: PlateCopies[]): void {
    this.change({
      files: (this.draft().files ?? []).map((file) =>
        file === changed ? { ...file, contents } : file,
      ),
    });
  }

  protected fileNameOf(file: FileForPlate): string {
    return plateFileName(this.detail(), file);
  }

  /** For answers the server refuses and that can't be changed in their own block. */
  protected chooseAgain(): void {
    this.change({ belongs_to: null, shapes: [], files: [], revision: null });
  }

  protected retrySliced(item: UploadItem<ImportDetail>): void {
    this.sliced()?.retry(item.id);
  }

  protected removeSliced(item: UploadItem<ImportDetail>): void {
    this.sliced()?.remove(item.id);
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

    if (!store || this.isAdding()) return;
    if (!(await store.flush()) || !this.canAdd()) {
      this.focusAnswer();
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
    const queue = this.sliced();

    if (!store || !queue) {
      return;
    }

    const before = this.slicedUpload();

    if (queue.isSending()) {
      this.toasts.error(`Wait until ${before!.file.name} is added. Nothing else was added.`);
      return;
    }

    if (!(await store.flush())) {
      store.say(`${file.name} wasn’t added. Your last change isn’t saved yet.`);
      return;
    }

    // The same file again goes with the same key, so it can't be stored twice.
    if (before && isSameFile(before.file, file)) {
      queue.retry(before.id);
      return;
    }

    if (before) {
      queue.remove(before.id);
    }

    queue.add([file]);
  }

  private whatIsLost(): string | null {
    const store = this.stored();

    if (!store) {
      return null;
    }

    if (store.notSaved() || store.conflicts().length > 0) {
      return 'Your last change isn’t saved.';
    }

    if (this.sliced()?.isSending()) {
      return 'The .gcode is still uploading.';
    }

    return null;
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
      const queue = new UploadQueue<ImportDetail>((upload) =>
        this.api.addSliced(importId, upload).pipe(
          tap((event) => {
            if (event.kind === 'done') {
              store.set(event.result);
            }
          }),
        ),
      );

      this.stored.set(store);
      this.sliced.set(queue);
      onCleanup(() => {
        queue.destroy();
        store.destroy();
      });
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

function isSameFile(first: File, second: File): boolean {
  return (
    first.name === second.name &&
    first.size === second.size &&
    first.lastModified === second.lastModified
  );
}
