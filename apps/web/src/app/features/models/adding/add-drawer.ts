/**
 * Add files, Add a revision and Attach sliced file (M13, M27, M42.5): one form around the files.
 * Reading, comparing and the questions are D3's; this form says where the files go and waits.
 */
import {
  Component,
  ElementRef,
  viewChild,
  DestroyRef,
  computed,
  inject,
  linkedSignal,
  signal,
} from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { createResource } from '../../../core/data/resource';
import { NewPlate } from '../../../shared/adding/new-plate';
import { PartPerShape } from '../../../shared/adding/part-per-shape';
import { PlatePerFile } from '../../../shared/adding/plate-per-file';
import { ProjectQuestion } from '../../../shared/adding/project-question';
import { UploadList, UploadRow } from '../../../shared/adding/upload-list';
import { WhichPlate, toBelongsTo } from '../../../shared/adding/which-plate';
import { ChooseFigures } from '../../../shared/figures/choose-figures';
import { OutcomeBlock } from '../../../shared/figures/outcome-block';
import { SlicedAsNow } from '../../../shared/figures/sliced-as-now';
import { HEIC_FILE_TYPES, PREFERRED_PHOTO_TYPES } from '../../../shared/pictures/photo-types';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  SurfaceRef,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { ModelContentChanges } from '../files/file-actions';
import { Change, ModelDraftStore, NewDraft } from './model-draft';

type Schemas = components['schemas'];

type Question = Schemas['filamentry__imports__schemas_adding__QuestionOut'];

export type AddPurpose = 'files' | 'revision' | 'attach';

export interface AddData {
  purpose: AddPurpose;

  modelId: string;

  /** For "files": where they belong at first; null is the whole model. For "attach": the plate's. */
  revisionId?: string | null;

  plateId?: string | null;

  /** Already chosen, by dropping them on the page. */
  files?: readonly File[];
}

const TITLES: Record<AddPurpose, string> = {
  files: 'Add files',
  revision: 'Add a revision',
  attach: 'Attach sliced file',
};

const ACCEPTED: Record<AddPurpose, string> = {
  files: [
    '.gcode,.3mf,.stl',
    PREFERRED_PHOTO_TYPES,
    '.jpeg,.jpg,.png,.webp',
    HEIC_FILE_TYPES,
    '.svg,.pdf,.txt,.md,.step,.stp,.f3d,.fcstd,.scad,.dxf,.obj,.zip',
  ].join(','),
  revision: '.stl,.3mf,.gcode',
  attach: '.3mf,.gcode',
};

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

/** The value of "Belongs to" for every place that is neither the model nor one of its revisions. */
const ELSEWHERE = 'elsewhere';

const PLACE_WORDS: Partial<Record<Schemas['BelongsTo']['kind'], string>> = {
  new_revision: 'New revision',
  plate: 'A plate',
  new_plate: 'A new plate',
  project: 'The project',
};

const WAITING: Record<string, string> = {
  reading: 'Comparing print settings',
  answer: 'Choose an answer first.',
  parts: 'Choose what each shape is first.',
  plate: 'Choose a plate first.',
  plate_contents: 'Say what is on the new plate.',
  nothing_to_add: 'Nothing to add yet.',
};

const REFUSED: Record<string, string> = {
  same_bytes: 'This file is here already.',
  cut_off: 'The file is cut off, so it isn’t added.',
  empty: 'The file is empty.',
  too_large: 'The file is larger than 1 GB.',
  type_not_accepted: 'This type can’t be added here.',
};

@Component({
  selector: 'app-model-add-drawer',
  imports: [
    Button,
    ChooseFigures,
    NewPlate,
    Note,
    OutcomeBlock,
    PartPerShape,
    PlatePerFile,
    ProjectQuestion,
    SlicedAsNow,
    SurfaceFrame,
    SurfaceMain,
    SurfaceOther,
    UploadList,
    WhichPlate,
  ],
  providers: [ModelDraftStore],
  templateUrl: './add-drawer.html',
})
class AddDrawer {
  protected readonly surface = injectSurface<AddData>();

  protected readonly data = this.surface.data;

  protected readonly store = inject(ModelDraftStore);

  private readonly api = inject(ApiClient);

  private readonly toasts = inject(Toasts);

  private readonly changes = inject(ModelContentChanges);

  protected readonly accept = ACCEPTED[this.data.purpose];

  /** For the revisions of "Belongs to" and the parts of a new plate. */
  protected readonly page = createResource({
    params: () => this.data.modelId,
    load: (id) =>
      this.api.get('/api/v1/catalogue/models/{model_id}/page', { path: { model_id: id } }),
  });

  protected readonly isDragOver = signal(false);

  protected readonly draft = this.store.draft;

  protected readonly typed = this.store.answers;

  protected readonly questions = computed(() => this.draft()?.questions ?? []);

  /** The server stops asking once answered; the question stays so the answer can be changed. */
  protected readonly placeQuestion = linkedSignal<
    { asked: Question | null; files: string },
    Question | null
  >({
    source: () => ({
      asked: this.questions().find((question) => ABOUT_THE_PLACE.has(question.code)) ?? null,
      files: this.fileKey(),
    }),
    computation: ({ asked, files }, previous) =>
      asked ?? (previous?.source.files === files ? previous.value : null),
  });

  private readonly fileKey = computed(() => {
    const leftOut = this.typed()?.left_out_files ?? [];

    return this.store
      .files()
      .map((file) => file.id)
      .filter((id) => !leftOut.includes(id))
      .join();
  });

  protected readonly parts = computed(() =>
    (this.page.data()?.parts?.parts ?? []).map((part) => ({
      id: part.id,
      name: part.name ?? 'Part without a name',
    })),
  );

  protected readonly revisions = computed(() => this.page.data()?.revisions ?? []);

  protected readonly rows = computed<UploadRow[]>(() => {
    const leftOut = this.typed()?.left_out_files ?? [];
    const read = this.store.files();
    const sending = this.store.queue
      .items()
      .filter((item) => item.state !== 'done')
      .map((item) => ({
        id: item.id,
        name: item.file.name,
        size: item.file.size,
        state: item.state,
        loaded: item.loaded,
        line: item.problem
          ? item.problem.isConnectionProblem
            ? 'No connection. It goes on by itself.'
            : (REFUSED[item.problem.code ?? ''] ?? item.problem.detail)
          : item.state === 'waiting'
            ? 'Waiting'
            : 'Uploading',
        word: item.state === 'stopped' ? 'Not added' : '',
        isBad: item.state === 'stopped',
        action: item.state === 'stopped' || item.state === 'retrying' ? 'Try again' : null,
      }));
    // A file the server has: it can't be taken out on its own, so its rows have no queue id.
    const arrived = read
      .map((file, index) => ({ file, index }))
      .filter(({ file }) => !leftOut.includes(file.id))
      .map(({ file, index }) => ({
        id: -1 - index,
        name: file.name,
        size: 0,
        state: 'done' as const,
        loaded: 0,
        line: file.problem_code
          ? (REFUSED[file.problem_code] ?? 'Kept, but not read.')
          : file.state === 'checking' || file.state === 'waiting'
            ? 'Reading'
            : 'Uploaded',
        word: '',
        isBad: !!file.problem_code,
        action: null,
      }));

    return [...arrived, ...sending];
  });

  private readonly files = viewChild<ElementRef<HTMLInputElement>>('chooser');
  protected readonly waitingWords = computed(() => {
    if (this.store.queue.isSending()) {
      return 'Uploading';
    }

    if (this.store.isComparing()) {
      return WAITING['reading'];
    }

    const code = this.draft()?.waiting_for[0];

    return code
      ? (WAITING[code] ?? 'Check the file choices.')
      : this.draft()?.can_save
        ? ''
        : 'Choose a file to add.';
  });

  protected readonly canAdd = computed(
    () => !!this.draft()?.can_save && !this.store.queue.isSending() && !this.store.isComparing(),
  );

  protected readonly addWords = computed(() => {
    const revision = this.draft()?.revisions[0];
    const leftOut = this.typed()?.left_out_files ?? [];
    const count = this.store.files().filter((file) => !leftOut.includes(file.id)).length;

    if (this.data.purpose === 'revision') {
      return revision ? `Add revision ${revision.label}` : 'Add revision';
    }

    return count > 1 ? `Add ${count} files` : 'Add';
  });

  protected readonly usesNow = computed(
    () => this.typed()?.revision?.use_now ?? this.draft()?.revisions[0]?.is_in_use ?? false,
  );

  /**
   * What "Belongs to" shows: what the server will do. It doesn't go by the revision the form was
   * opened from when it can read a file, so `ELSEWHERE` then says what it does instead.
   */
  protected readonly belongsTo = computed(() => {
    const chosen = this.typed()?.belongs_to;

    if (chosen) {
      if (chosen.kind === 'whole_model') {
        return '';
      }

      return chosen.kind === 'revision' ? (chosen.revision_id ?? '') : ELSEWHERE;
    }

    const leftOut = this.typed()?.left_out_files ?? [];
    const read = this.store.files().filter((file) => !leftOut.includes(file.id));

    if (read.length === 0) {
      return this.data.revisionId ?? '';
    }

    return read.some((file) => file.is_printable) ? ELSEWHERE : '';
  });

  protected readonly elsewhereWords = computed(() => {
    const chosen = this.typed()?.belongs_to;

    if (chosen) {
      return PLACE_WORDS[chosen.kind] ?? 'Where it fits';
    }

    if (this.draft()?.revisions.length) {
      return 'New revision';
    }

    return this.placeQuestion() ? 'Choose' : 'Where it fits';
  });

  protected readonly tickPlates = computed(() => this.platesOf('tick_sliced_as_now'));

  protected readonly figurePlates = computed(() => this.platesOf('keep_or_new_figures'));

  /**
   * A shape that the revision doesn't have (D2 M28.27). The server asks it like a close shape,
   * with no likeness named; the words here are its own.
   */
  protected readonly otherShape = computed(() => {
    const question = this.placeQuestion();
    const choices = question?.choices ?? [];

    if (question?.code !== 'close_shape' || choices.some((choice) => choice.match)) {
      return null;
    }

    const asNew = choices.find((choice) => choice.kind === 'new_revision');
    const addTo = choices.find((choice) => choice.kind === 'revision');

    if (!asNew || !addTo) {
      return null;
    }

    return [
      { words: 'It’s a new revision', belongsTo: toBelongsTo(asNew) },
      { words: `Add it to revision ${addTo.revision_label}`, belongsTo: toBelongsTo(addTo) },
    ];
  });

  protected readonly unsaved = computed(() => {
    if (this.store.isInDoubt()) {
      return 'These files may be added already. Look at the model before you add them again.';
    }

    return this.store.files().length > 0 || this.store.queue.items().length > 0
      ? 'These files aren’t added yet.'
      : null;
  });

  constructor() {
    const { purpose, modelId, revisionId, plateId } = this.data;
    const start: NewDraft = {
      model_id: modelId,
      purpose,
      revision_id: purpose === 'attach' || purpose === 'files' ? (revisionId ?? null) : null,
      plate_id: plateId ?? null,
    };

    this.store.begin(start);
    this.store.add(this.data.files ?? []);
    inject(DestroyRef).onDestroy(() => {
      // The page behind shows what was saved, if it was.
      if (this.store.isInDoubt()) {
        this.changes.note();
      }

      this.store.destroy();
    });
  }

  protected choose(input: HTMLInputElement): void {
    this.store.add([...(input.files ?? [])]);
    input.value = '';
  }

  protected drop(event: DragEvent): void {
    event.preventDefault();
    this.isDragOver.set(false);
    this.store.add([...(event.dataTransfer?.files ?? [])]);
  }

  protected over(event: DragEvent): void {
    event.preventDefault();
    this.isDragOver.set(true);
  }

  /** A file that is at the server is left out of what is added; a queued one stops. */
  protected takeOut(id: number): void {
    if (id >= 0) {
      this.store.queue.remove(id);
      return;
    }

    const file = this.store.files()[-1 - id];

    this.change((answers) => ({ left_out_files: [...(answers.left_out_files ?? []), file.id] }));
  }

  protected retry(id: number): void {
    this.store.queue.retry(id);
  }

  protected change(change: Change): void {
    void this.store.change(change);
  }

  protected answerPlace(belongsTo: Schemas['BelongsTo']): void {
    if (belongsTo.kind !== 'new_model') {
      this.change({ belongs_to: belongsTo });
    }
  }

  protected setBelongsTo(revisionId: string): void {
    this.change({
      belongs_to: revisionId
        ? { kind: 'revision', revision_id: revisionId, contents: [] }
        : { kind: 'whole_model', model_id: this.data.modelId, contents: [] },
    });
  }

  protected setWords(field: 'label' | 'note', value: string): void {
    this.change((answers) => ({
      revision: { ...answers.revision, [field]: value.trim() || null },
    }));
  }

  protected setUseNow(isOn: boolean): void {
    this.change((answers) => ({ revision: { ...answers.revision, use_now: isOn } }));
  }

  protected setContents(contents: Schemas['PlateCopiesIn'][]): void {
    this.change((answers) => ({ belongs_to: { ...answers.belongs_to!, contents } }));
  }

  protected async add(): Promise<void> {
    if (!this.canAdd()) {
      this.files()?.nativeElement.focus();
      return;
    }

    const isNewRevision = this.data.purpose === 'revision' || !!this.draft()?.revisions.length;
    const words = isNewRevision ? (this.typed()?.revision ?? {}) : null;

    this.surface.setSaving(true);

    const isAdded = await this.store.save(words);

    this.surface.setSaving(false);

    if (isAdded) {
      this.surface.close();
      this.toasts.success(this.data.purpose === 'revision' ? 'Revision added' : 'Files added');
      this.changes.note();
    }
  }

  private platesOf(code: Question['code']): string[] {
    return this.questions().find((question) => question.code === code)?.plates ?? [];
  }
}

export function openAddDrawer(
  surfaces: Surfaces,
  data: AddData,
  origin?: HTMLElement,
): SurfaceRef<void> {
  return surfaces.open<AddDrawer, AddData>(AddDrawer, {
    kind: 'drawer',
    title: TITLES[data.purpose],
    origin,
    data,
  });
}

export function openAttach(
  surfaces: Surfaces,
  data: Omit<AddData, 'purpose'>,
  origin: HTMLElement,
): void {
  openAddDrawer(surfaces, { ...data, purpose: 'attach' }, origin);
}
