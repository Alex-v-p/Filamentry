/**
 * What every place does with one file of a model: download it, copy its name or folder path, and the
 * note that names which file to slice (D2, "The file to print"). Other slices use these.
 */
import { DOCUMENT } from '@angular/common';
import { Component, Injectable, computed, inject, input, signal } from '@angular/core';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions } from '../../../core/saves/save-actions';
import { Clipboard } from '../../../shared/ui/feedback/clipboard';
import { Toasts } from '../../../shared/ui/toast';

export type FileRow = components['schemas']['FileRow'];

export type NamedFile = Pick<FileRow, 'id' | 'name' | 'watched_path'>;

/**
 * Goes up after a form saved files, plates or figures. The files block is always on the model page,
 * so it tells the page to read itself again, also for a form that was opened from the address.
 */
@Injectable({ providedIn: 'root' })
export class ModelContentChanges {
  private readonly number = signal(0);

  readonly count = this.number.asReadonly();

  note(): void {
    this.number.update((number) => number + 1);
  }
}

@Injectable({ providedIn: 'root' })
export class FileActions {
  private readonly document = inject(DOCUMENT);

  private readonly clipboard = inject(Clipboard);

  private readonly toasts = inject(Toasts);

  private readonly api = inject(ApiClient);

  private readonly actions = inject(SaveActions);

  private readonly changes = inject(ModelContentChanges);

  savedFigureChange(text: string, eventId: string | null | undefined): void {
    this.changes.note();
    this.toasts.success(text, {
      action: eventId
        ? { label: 'Undo', run: () => this.undoFigureChange(eventId) }
        : undefined,
    });
  }

  private undoFigureChange(eventId: string): Promise<unknown> {
    return this.actions.run<unknown>({
      doing: 'undoing the file change',
      notDone: 'Couldn’t undo the file change.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/imports/figure-events/{event_id}/undo', {
          path: { event_id: eventId },
          idempotencyKey,
        }),
      readStored: (stored) => of(stored),
      done: () => {
        this.changes.note();
        return { text: 'Undone' };
      },
    });
  }

  /** The original, byte for byte. The server names the file. */
  download(modelFileId: string): void {
    const link = this.document.createElement('a');

    link.href = `/api/v1/library/files/${modelFileId}/download`;
    link.download = '';
    link.click();
    this.toasts.success('Download started');
  }

  async copyName(name: string): Promise<void> {
    await this.copy(name, 'File name copied');
  }

  /** The name of the watched folder and the path inside it: the app knows no drive letters. */
  async copyFolderPath(path: string): Promise<void> {
    await this.copy(path, 'Folder path copied');
  }

  private async copy(text: string, done: string): Promise<void> {
    if (await this.clipboard.write(text)) {
      this.toasts.success(done);
    } else {
      this.toasts.error(`Couldn’t copy. Copy it by hand: ${text}`);
    }
  }
}

/** "Slice sleeve-b.3mf first" with what to do with that file. Without one: nothing to open. */
@Component({
  selector: 'app-slice-first',
  host: { class: 'col g8' },
  template: `
    @if (file(); as file) {
      <p class="s [overflow-wrap:anywhere]">
        <b>{{ words() }}</b>
      </p>

      <div class="row wrap g8">
        <button type="button" class="btn sm" (click)="actions.download(file.id)">Download</button>

        <button type="button" class="btn sm" (click)="actions.copyName(file.name)">
          Copy file name
        </button>

        @if (file.watched_path; as path) {
          <button type="button" class="btn sm" (click)="actions.copyFolderPath(path)">
            Copy folder path
          </button>
        }
      </div>
    } @else {
      <p class="s">There is no file to open here</p>
    }
  `,
})
export class SliceFirstNote {
  readonly file = input.required<NamedFile | null>();

  /** When it has to be done, such as "before you print"; empty says "first". */
  readonly before = input('');

  protected readonly actions = inject(FileActions);

  protected readonly words = computed(
    () => `Slice ${this.file()?.name} ${this.before() || 'first'}`,
  );
}
