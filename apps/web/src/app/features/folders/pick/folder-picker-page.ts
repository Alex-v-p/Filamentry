/** Choose a folder (B46). It shows only names below the location; there is no field for a path. */
import {
  Component,
  DestroyRef,
  ElementRef,
  computed,
  inject,
  signal,
  viewChildren,
} from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { firstValueFrom, of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import { PendingSaves } from '../../../core/saves/pending-saves';
import type { SaveEnd, TrackedSave } from '../../../core/saves/tracked-save';
import { Button } from '../../../shared/ui/button/button';
import { Note } from '../../../shared/ui/feedback';
import {
  SubmitFeedback,
  SubmitFeedbackDirective,
  SubmitFieldDirective,
  SubmitSummary,
} from '../../../shared/ui/forms';
import { Icon } from '../../../shared/ui/icon/icon';
import type { Folder, TreeEntry } from '../data/folder-types';
import { fileCount } from '../data/folder-words';
import { isInside, moveFor, visibleRows, watchedBelow } from './folder-tree';

@Component({
  selector: 'app-folder-picker-page',
  imports: [
    Button,
    Icon,
    Note,
    RouterLink,
    SubmitFeedbackDirective,
    SubmitFieldDirective,
    SubmitSummary,
  ],
  templateUrl: './folder-picker-page.html',
  host: { class: 'col g16' },
})
export class FolderPickerPage {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly pending = inject(PendingSaves);

  private readonly destroy = inject(DestroyRef);

  protected readonly waiting = signal<TrackedSave<{ id: string }> | null>(null);

  protected readonly fileCount = fileCount;

  private readonly items = viewChildren<ElementRef<HTMLElement>>('item');

  private readonly children = signal<ReadonlyMap<string, readonly TreeEntry[]>>(new Map());

  private readonly open = signal<ReadonlySet<string>>(new Set());

  private readonly watched = signal<string[]>([]);

  protected readonly hasLocation = signal<boolean | null>(null);

  protected readonly problem = signal('');

  protected readonly focused = signal(0);

  protected readonly chosen = signal<TreeEntry | null>(null);

  protected readonly inner = signal<'replace' | 'keep_both'>('keep_both');

  protected readonly reviewFirst = signal(false);

  protected readonly rows = computed(() => visibleRows(this.children(), this.open()));

  protected readonly isInsideWatched = computed(() => {
    const chosen = this.chosen();

    return !!chosen && isInside(chosen.path, this.watched());
  });

  protected readonly around = computed(() => {
    const chosen = this.chosen();

    return chosen ? watchedBelow(chosen.path, this.watched()) : [];
  });

  protected readonly feedback = new SubmitFeedback({
    revision: () => this.chosen()?.path,
    validate: () => {
      if (this.hasLocation() !== true) {
        return [{ message: 'A model folder needs to be connected.' }];
      }

      if (!this.chosen()) {
        return [{ field: 'path', message: 'Choose a folder first.' }];
      }

      return this.isInsideWatched()
        ? [{ field: 'path', message: 'This folder is watched already. Choose another folder.' }]
        : [];
    },
    submit: () => this.watch(),
    noAnswer: () => this.waiting() !== null,
    checkAgain: async () => {
      const save = this.waiting();
      if (save) {
        await this.pending.lookUp(save);
      }
    },
  });

  protected readonly isSaving = this.feedback.busy;

  constructor() {
    void this.start();
  }

  protected async start(): Promise<void> {
    this.problem.set('');

    try {
      const folders: Folder[] = await firstValueFrom(this.api.get('/api/v1/imports/folders'));

      this.watched.set(folders.map((folder) => folder.path));
    } catch (error) {
      this.problem.set(ApiProblem.from(error).detail);
      return;
    }

    await this.load('');
  }

  protected async toggle(path: string): Promise<void> {
    const next = new Set(this.open());

    if (!next.delete(path)) {
      next.add(path);

      if (!this.children().has(path) && !(await this.load(path))) {
        return;
      }
    }

    this.open.set(next);
  }

  protected choose(index: number): void {
    this.focused.set(index);
    this.chosen.set(this.rows()[index].entry);
    this.feedback.corrected('path');
  }

  protected chooseRoot(): void {
    this.chosen.set({
      path: '.',
      name: 'Entire model folder',
      readable_files: null,
      has_subfolders: true,
      is_watched: this.watched().includes('.'),
    });
    this.feedback.corrected('path');
  }

  protected onKey(event: KeyboardEvent, index: number): void {
    const move = moveFor(event.key, this.rows(), index);

    if (!move) {
      return;
    }

    event.preventDefault();

    if (move.kind === 'focus') {
      this.focused.set(move.index);
      this.items()[move.index]?.nativeElement.focus();
    } else if (move.kind === 'choose') {
      this.choose(index);
    } else {
      void this.toggle(move.path);
    }
  }

  private async watch(): Promise<void> {
    const chosen = this.chosen()!;
    const automatic = !this.reviewFirst();
    const body = {
      path: chosen.path,
      interval: '10m' as const,
      include_root: chosen.path === '.',
      automatic,
      inner_folders: this.inner(),
    };

    const save = this.pending.startQuick<typeof body, { id: string }>(
      body,
      (snapshot, key) =>
        this.api.post('/api/v1/imports/folders', {
          body: snapshot as components['schemas']['NewFolderIn'],
          idempotencyKey: key,
        }),
      (result) => of(result as { id: string }),
    );
    const end = await save.send();

    if (end) {
      await this.follow(end, automatic, false);
    } else {
      this.waiting.set(save);
      void save.ended.then((result) => this.follow(result, automatic, true));
    }
  }

  private async follow(
    end: SaveEnd<{ id: string }>,
    automatic: boolean,
    late: boolean,
  ): Promise<void> {
    if (this.destroy.destroyed) {
      return;
    }

    this.waiting.set(null);

    if (end.kind === 'refused' || end.kind === 'closed') {
      this.feedback.refuse(end.problem);

      if (late) {
        this.feedback.present(false);
      }
      return;
    }

    if (end.kind === 'done' && end.saved) {
      const destination = ['/folders', end.saved.id];

      if (!automatic) {
        destination.push('first-look');
      }

      await this.router.navigate(destination);
    }
  }

  private async load(under: string): Promise<boolean> {
    try {
      const tree = await firstValueFrom(
        this.api.get('/api/v1/imports/folders/tree', {
          query: { under: under || undefined },
        }),
      );

      this.hasLocation.set(tree.has_location);
      this.children.update((before) => new Map(before).set(under, tree.entries));
    } catch (error) {
      this.problem.set(ApiProblem.from(error).detail);
      return false;
    }

    return true;
  }
}
