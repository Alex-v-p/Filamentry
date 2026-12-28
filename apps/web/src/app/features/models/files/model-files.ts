/**
 * The files of "Files and sources" (M2.2, M2.3, M28); the links below them are the page's own.
 * First the files you can print or slice, then the others, as the server sends them.
 */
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

import { ApiClient } from '../../../core/api/api-client';
import { randomId } from '../../../core/api/random-id';
import { ApiProblem } from '../../../core/api/problem';
import { Connection } from '../../../core/shell/connection';
import { createResource } from '../../../core/data/resource';
import { formatFileSize } from '../../../shared/adding/file-size';
import { viewPictures } from '../../../shared/pictures/picture-viewer';
import { Icon } from '../../../shared/ui/icon/icon';
import { MenuEntry, Surfaces, confirmDelete, openMenu } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { openAddDrawer } from '../adding/add-drawer';
import { ModelStore } from '../data/model-store';
import { FileActions, FileRow, ModelContentChanges } from './file-actions';
import { openFileDialog } from './file-dialogs';
import { openAddFiles } from './open-add-files';

const SHOWN_AT_FIRST = 4;

const PRINTABLE = /\.(stl|3mf|gcode)$/i;

@Component({
  selector: 'app-model-files',
  imports: [Icon],
  host: {
    class: 'col g8 mb-4',
    '(document:dragover)': 'onDragOver($event)',
    '(document:drop)': 'onDrop($event)',
  },
  template: `
    @if (data.data(); as known) {
      @if (known.is_being_added) {
        <p class="s m" role="status">A file is being added.</p>
      }

      @if (rows().length > 0) {
        <ul class="panel col" aria-live="polite">
          @for (row of rows(); track row.file.id) {
            <li class="row g12 border-line px-4 py-3 not-first:border-t">
              @if (row.picture; as picture) {
                @let failed = previewFailures().has(row.file.id);

                <button
                  type="button"
                  class="btn quiet shrink-0 p-0"
                  [attr.aria-label]="(failed ? 'Try again for ' : 'View ') + row.file.name"
                  (click)="view(row.file, picture, $event)"
                >
                  @if (failed) {
                    Try again
                  } @else {
                    <img
                      class="h-10 w-12 rounded object-cover"
                      alt=""
                      loading="lazy"
                      [src]="picture"
                      (error)="previewFailed(row.file.id)"
                    />
                  }
                </button>
              } @else {
                <app-icon [name]="row.file.state === 'ready' ? 'file' : 'warn'" />
              }

              <span class="min-w-0 grow [overflow-wrap:anywhere]">
                <b class="block">{{ row.file.name }}</b>

                <span class="s m block">{{ row.details }}</span>

                @for (note of row.notes; track $index) {
                  <span class="s block">{{ note }}</span>
                }

                @if (row.picture && previewFailures().has(row.file.id)) {
                  <span class="s block">The preview couldn’t load.</span>
                }
              </span>

              <button
                type="button"
                class="btn quiet icon"
                [attr.aria-label]="'More for ' + row.file.name"
                (click)="more(row.file, $event)"
              >
                <app-icon name="more" />
              </button>
            </li>
          }
        </ul>
      } @else {
        <p class="m">No files yet.</p>
      }

      <div class="row wrap g12">
        @if (hiddenCount() > 0) {
          <button type="button" class="link" (click)="isAllOpen.set(true)">
            Show {{ hiddenCount() }} more
          </button>
        } @else if (isAllOpen() && known.files.length > ${SHOWN_AT_FIRST}) {
          <button type="button" class="link" (click)="isAllOpen.set(false)">Show fewer</button>
        }

        <button
          type="button"
          class="btn sm"
          [disabled]="connection.isOffline()"
          (click)="addFile()"
        >
          Add file
        </button>
      </div>
    } @else if (data.problem()) {
      <p class="m" role="alert">The files didn’t load.</p>

      <button type="button" class="btn sm self-start" (click)="data.reload()">Try again</button>
    } @else {
      <p class="s m" role="status">Loading</p>
    }
  `,
})
export class ModelFiles {
  readonly modelId = input.required<string>();

  readonly revisionId = input.required<string | null>();

  /** Something of the model was saved: the page reads it again. */
  readonly changed = output<void>();

  protected readonly connection = inject(Connection);

  private readonly api = inject(ApiClient);

  private readonly store = inject(ModelStore, { optional: true });

  private readonly surfaces = inject(Surfaces);

  private readonly actions = inject(FileActions);

  private readonly toasts = inject(Toasts);

  private readonly changes = inject(ModelContentChanges);

  protected readonly isAllOpen = signal(false);

  protected readonly previewFailures = signal<ReadonlySet<string>>(new Set());

  protected readonly data = createResource({
    params: () => ({ id: this.modelId(), at: this.store?.page.updatedAt() ?? 0 }),
    load: ({ id }) =>
      this.api.get('/api/v1/catalogue/models/{model_id}/files', { path: { model_id: id } }),
    keepPrevious: true,
  });

  protected readonly rows = computed(() => {
    const files = this.data.data()?.files ?? [];
    const shown = this.isAllOpen() ? files : files.slice(0, SHOWN_AT_FIRST);

    return shown.map((file) => ({
      file,
      details: detailsOf(file),
      notes: notesOf(file),
      picture: file.kind === 'picture' ? `/api/v1/library/files/${file.id}/picture` : null,
    }));
  });

  protected readonly hiddenCount = computed(
    () => (this.data.data()?.files.length ?? 0) - this.rows().length,
  );

  constructor() {
    const before = this.changes.count();

    effect(() => {
      if (this.changes.count() > before) {
        untracked(() => {
          this.isAllOpen.set(true);
          this.changed.emit();
          this.data.reload();
        });
      }
    });
  }

  /** Without this the browser opens a dropped file and leaves the app. */
  protected onDragOver(event: DragEvent): void {
    if (event.dataTransfer?.types.includes('Files')) {
      event.preventDefault();
    }
  }

  /** Only files to print or slice open "Add a revision"; anything else opens "Add files". */
  protected onDrop(event: DragEvent): void {
    const files = [...(event.dataTransfer?.files ?? [])];

    if (files.length === 0) {
      return;
    }

    event.preventDefault();

    // Over an open drawer or menu only its own drop area takes files.
    const isOverSurface = !!(event.target as Element).closest?.('.cdk-overlay-container');

    if (isOverSurface || this.connection.isOffline()) {
      return;
    }

    const isRevision = files.every((file) => PRINTABLE.test(file.name));

    openAddDrawer(this.surfaces, {
      purpose: isRevision ? 'revision' : 'files',
      modelId: this.modelId(),
      files,
    });
  }

  protected addFile(): void {
    openAddFiles(this.surfaces, { modelId: this.modelId(), revisionId: null });
  }

  protected view(file: FileRow, url: string, event: Event): void {
    if (this.previewFailures().has(file.id)) {
      this.previewFailures.update((failures) => {
        const remaining = new Set(failures);
        remaining.delete(file.id);
        return remaining;
      });
      return;
    }

    void viewPictures(
      this.surfaces,
      { pictures: [{ id: file.id, url, takenAt: null, note: file.name }], startAt: file.id },
      event.currentTarget as HTMLElement,
    );
  }

  protected previewFailed(fileId: string): void {
    this.previewFailures.update((failures) => new Set([...failures, fileId]));
  }

  protected more(file: FileRow, event: Event): void {
    const origin = event.currentTarget as HTMLElement;
    const isOffline = this.connection.isOffline();
    const unavailable = isOffline ? 'No connection' : undefined;
    const isWatched = file.watched_path !== null;
    const revisions = (this.store?.data()?.revisions ?? []).map(({ id, label }) => ({ id, label }));
    const entries: MenuEntry[] = [
      { text: 'Download', unavailable, run: () => this.actions.download(file.id) },
      { text: 'Copy file name', run: () => void this.actions.copyName(file.name) },
    ];

    if (file.watched_path !== null) {
      const path = file.watched_path;

      entries.push({
        text: 'Copy folder path',
        run: () => void this.actions.copyFolderPath(path),
      });
    }

    entries.push({
      text: 'Rename',
      unavailable: isWatched ? 'It is named in its folder' : unavailable,
      run: () =>
        openFileDialog(this.surfaces, { modelId: this.modelId(), file, revisions: [] }, origin),
    });

    if (revisions.some((revision) => revision.id !== file.revision_id)) {
      entries.push({
        text: 'Move to another revision',
        unavailable,
        run: () =>
          openFileDialog(this.surfaces, { modelId: this.modelId(), file, revisions }, origin),
      });
    }

    entries.push('separator', {
      text: isWatched ? 'Forget this file' : 'Remove file',
      danger: true,
      unavailable,
      run: () => (isWatched ? this.forget(file) : this.remove(file, origin)),
    });

    openMenu(this.surfaces, { title: `More for ${file.name}`, origin, entries });
  }

  private removal(file: FileRow, idempotencyKey: string) {
    return this.api.delete('/api/v1/imports/models/{model_id}/files/{model_file_id}', {
      path: { model_id: this.modelId(), model_file_id: file.id },
      idempotencyKey,
    });
  }

  private remove(file: FileRow, origin: HTMLElement): void {
    const consequence = [
      file.project_of.length > 0 ? 'It is your project. The figures that came from it stay.' : '',
      file.same_file.length > 0 ? `${file.same_file[0].model_name} keeps it.` : '',
      'This can’t be undone.',
    ]
      .filter(Boolean)
      .join(' ');

    void confirmDelete(this.surfaces, {
      title: 'Remove this file?',
      names: [file.name],
      consequence,
      keep: 'Keep file',
      delete: 'Remove file',
      origin,
      run: (idempotencyKey) => this.removal(file, idempotencyKey),
      deletedLater: () => this.changes.note(),
    }).closed.then((isRemoved) => {
      if (isRemoved) {
        this.toasts.success('File removed');
        this.changes.note();
      }
    });
  }

  private forget(file: FileRow): void {
    this.removal(file, randomId()).subscribe({
      next: (done) => {
        const eventId = done.event_id;

        this.toasts.success('File forgotten', {
          action: eventId ? { label: 'Undo', run: () => this.undo(eventId) } : undefined,
        });
        this.changes.note();
      },
      error: (error: unknown) => this.toasts.error(ApiProblem.from(error).detail),
    });
  }

  private undo(eventId: string): void {
    this.api
      .post('/api/v1/imports/figure-events/{event_id}/undo', {
        path: { event_id: eventId },
        idempotencyKey: randomId(),
      })
      .subscribe({
        next: () => {
          this.toasts.success('Undone');
          this.changes.note();
        },
        error: (error: unknown) => this.toasts.error(ApiProblem.from(error).detail),
      });
  }
}

function detailsOf(file: FileRow): string {
  const parts = [
    formatFileSize(file.size_bytes),
    file.revision_label ? `revision ${file.revision_label}` : 'whole model',
    file.part_name,
    file.watched_path ? 'from a watched folder' : null,
  ];

  return parts.filter(Boolean).join(', ');
}

function notesOf(file: FileRow): string[] {
  const notes: string[] = [];

  if (file.project_of.length > 0) {
    notes.push('Your project');
  }

  if (file.state === 'missing') {
    notes.push('Not found in its folder. Filamentry still has its copy.');
  }

  if (file.state === 'not_read') {
    notes.push('Kept but not read.');
  }

  if (file.folder_offline_since) {
    notes.push('Folder offline.');
  }

  if (file.kind === 'gcode') {
    notes.push('For the figures only');
  }

  return notes;
}
