/** Choose a folder (B46). It shows only names below the location; there is no field for a path. */
import { Component, ElementRef, computed, inject, signal, viewChildren } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { RequestKey } from '../../../core/api/idempotency';
import { ApiProblem } from '../../../core/api/problem';
import { Note } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import type { Folder, TreeEntry } from '../data/folder-types';
import { fileCount } from '../data/folder-words';
import { isInside, moveFor, visibleRows, watchedBelow } from './folder-tree';

@Component({
  selector: 'app-folder-picker-page',
  imports: [Icon, Note, RouterLink],
  templateUrl: './folder-picker-page.html',
  host: { class: 'col g16' },
})
export class FolderPickerPage {
  private readonly api = inject(ApiClient);

  private readonly router = inject(Router);

  private readonly key = new RequestKey();

  protected readonly fileCount = fileCount;

  private readonly items = viewChildren<ElementRef<HTMLElement>>('item');

  private readonly children = signal<ReadonlyMap<string, readonly TreeEntry[]>>(new Map());

  private readonly open = signal<ReadonlySet<string>>(new Set());

  private readonly watched = signal<string[]>([]);

  protected readonly hasLocation = signal<boolean | null>(null);

  protected readonly problem = signal('');

  protected readonly focused = signal(0);

  protected readonly chosen = signal<TreeEntry | null>(null);

  protected readonly inner = signal<'replace' | 'keep_both'>('replace');

  protected readonly isStarting = signal(false);

  protected readonly rows = computed(() => visibleRows(this.children(), this.open()));

  protected readonly isInsideWatched = computed(() => {
    const chosen = this.chosen();

    return !!chosen && isInside(chosen.path, this.watched());
  });

  protected readonly around = computed(() => {
    const chosen = this.chosen();

    return chosen ? watchedBelow(chosen.path, this.watched()) : [];
  });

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

  protected async watch(): Promise<void> {
    const chosen = this.chosen();

    if (!chosen || this.isInsideWatched() || this.isStarting()) {
      return;
    }

    const body = {
      path: chosen.path,
      interval: '10m' as const,
      inner_folders: this.inner(),
    };

    this.isStarting.set(true);

    try {
      const folder = await firstValueFrom(
        this.api.post('/api/v1/imports/folders', {
          body,
          idempotencyKey: this.key.keyFor(body),
        }),
      );

      await this.router.navigate(['/folders', folder.id, 'first-look']);
    } catch (error) {
      const problem = ApiProblem.from(error);

      if (!problem.isConnectionProblem) {
        this.key.reset();
      }

      this.problem.set(problem.detail);
    } finally {
      this.isStarting.set(false);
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
