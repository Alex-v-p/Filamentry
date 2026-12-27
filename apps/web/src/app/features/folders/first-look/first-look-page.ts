/** The first look at a folder (B13, B90, B91). Choices are saved at once; leaving never asks. */
import { Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { ApiProblem } from '../../../core/api/problem';
import { createResource } from '../../../core/data/resource';
import { ClosedForm, PendingSaves } from '../../../core/saves/pending-saves';
import { SaveActions } from '../../../core/saves/save-actions';
import {
  LoadContent,
  LoadSkeleton,
  LoadState,
  Note,
  ProgressBar,
} from '../../../shared/ui/feedback';
import { SearchField } from '../../../shared/ui/forms';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import type { FirstLook, Group, GroupChoice, GroupStanding } from '../data/folder-types';
import { STANDING_WORDS, reasonsOf } from '../data/folder-words';
import { keepFresh } from '../data/refresh';
import { GroupDialog, GroupDialogData, KeptChoice } from './group-dialog';

const STEP = 50;

/** The server gives at most this many groups at once. */
const MOST = 200;

const CHIPS: readonly (GroupStanding | 'all')[] = ['all', 'needs_you', 'ready', 'left_out'];

/** Under this name an unsaved choice about one group is kept. */
const keptId = (folderId: string, key: string): string => `first-look.${folderId}.${key}`;

@Component({
  selector: 'app-first-look-page',
  imports: [LoadContent, LoadSkeleton, LoadState, Note, ProgressBar, RouterLink, SearchField],
  templateUrl: './first-look-page.html',
  host: { class: 'col g16' },
})
export class FirstLookPage {
  /** From the address. */
  readonly folderId = input.required<string>();

  /** From "Open again": the group whose unsaved choice opens. */
  readonly group = input<string>();

  private readonly api = inject(ApiClient);

  private readonly actions = inject(SaveActions);

  private readonly pending = inject(PendingSaves);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  protected readonly chips = CHIPS;

  protected readonly standingWords = STANDING_WORDS;

  protected readonly reasonsOf = reasonsOf;

  protected readonly standing = signal<GroupStanding | 'all'>('all');

  protected readonly text = signal('');

  protected readonly shown = signal(STEP);

  protected readonly opened = signal<ReadonlySet<string>>(new Set());

  protected readonly isAdding = signal(false);

  /** The choices still being saved; false once one of them didn't work. Null when none are. */
  private choosing: Promise<boolean> | null = null;

  protected readonly look = createResource<Record<string, unknown>, FirstLook>({
    params: () => ({
      folderId: this.folderId(),
      standing: this.standing() === 'all' ? undefined : this.standing(),
      text: this.text() || undefined,
      limit: this.shown(),
    }),
    load: ({ folderId, ...query }) =>
      this.api.get('/api/v1/imports/folders/{folder_id}/first-look', {
        path: { folder_id: folderId as string },
        query,
      }),
    keepPrevious: true,
  });

  protected readonly groups = computed(() => this.look.data()?.groups.items ?? []);

  constructor() {
    keepFresh(
      computed(() => {
        const state = this.look.data()?.state;

        return state === 'reading' || state === 'adding';
      }),
      () => this.look.reload(),
    );

    effect(() => {
      const key = this.group();

      if (key && this.look.data()) {
        untracked(() => void this.openAgain(key));
      }
    });
  }

  protected filter(standing: GroupStanding | 'all'): void {
    this.standing.set(standing);
    this.shown.set(STEP);
  }

  protected search(text: string): void {
    this.text.set(text);
    this.shown.set(STEP);
  }

  protected more(): void {
    this.shown.update((now) => Math.min(now + STEP, MOST));
  }

  protected toggleFiles(key: string): void {
    const next = new Set(this.opened());

    if (!next.delete(key)) {
      next.add(key);
    }

    this.opened.set(next);
  }

  protected async tick(group: Group, event: Event): Promise<void> {
    const box = event.target as HTMLInputElement;
    const isTicked = box.checked;
    const isSaved = await this.choose({ groups: [{ key: group.key, is_ticked: isTicked }] });

    if (isSaved) {
      return;
    }

    // A later click on the same box may still be on its way.
    while (this.choosing) {
      await this.choosing;
    }

    // The data didn't change, so the binding alone would leave the box as it was clicked.
    const now = this.groups().find((one) => one.key === group.key) ?? group;

    box.checked = now.is_ticked;
  }

  protected bringBack(group: Group): void {
    void this.choose({ groups: [{ key: group.key, is_ticked: true }] });
  }

  protected setCollection(event: Event): void {
    const collection = (event.target as HTMLInputElement).value.trim();

    void this.choose({ collection: collection || null });
  }

  protected edit(group: Group, origin: HTMLElement): Promise<void> {
    return this.openDialog(group, this.takeKept(group.key), origin);
  }

  private async openAgain(key: string): Promise<void> {
    const left = this.takeKept(key);

    if (!left) {
      return;
    }

    // Before the dialog opens: a change of address would close it.
    await this.router.navigate([], { queryParams: {}, replaceUrl: true });
    await this.openDialog(left.contents.group, left);
  }

  private takeKept(key: string): ClosedForm<KeptChoice, unknown> | null {
    return this.pending.take<KeptChoice, unknown>(keptId(this.folderId(), key));
  }

  private async openDialog(
    group: Group,
    left: ClosedForm<KeptChoice, unknown> | null,
    origin?: HTMLElement,
  ): Promise<void> {
    const folderId = this.folderId();
    const address = `/folders/${folderId}/first-look?group=${encodeURIComponent(group.key)}`;
    const data: GroupDialogData = {
      group,
      left,
      keptId: keptId(folderId, group.key),
      reopen: () => void this.router.navigateByUrl(address),
      saved: () => this.look.reload(),
      others: this.groups()
        .filter((one) => one.key !== group.key && one.standing !== 'already_here')
        .map(({ key, name }) => ({ key, name })),
      readVersion: async () => {
        await this.choosing;

        return (await this.read({ limit: 1 })).version;
      },
      send: (choice, version, key) =>
        this.api.patch('/api/v1/imports/folders/{folder_id}/first-look', {
          path: { folder_id: folderId },
          body: { version, groups: [choice] },
          idempotencyKey: key,
        }),
    };
    const dialog = this.surfaces.open<GroupDialog, GroupDialogData, void>(GroupDialog, {
      kind: 'dialog',
      title: 'What are these files?',
      data,
      origin,
      width: 560,
      ignoreOutsideClick: true,
    });

    await dialog.closed;
    this.look.reload();
  }

  protected async cancel(): Promise<void> {
    await this.actions.run({
      doing: 'cancelling the first look',
      notDone: 'The folder is still being read.',
      send: (key) =>
        this.api.delete('/api/v1/imports/folders/{folder_id}/first-look', {
          path: { folder_id: this.folderId() },
          idempotencyKey: key,
        }),
      done: () => void this.router.navigateByUrl('/folders'),
    });
  }

  /** "Add 9 models", or "Not now" with no groups. Regular checks start with either. */
  protected async add(isNotNow: boolean): Promise<void> {
    if (!this.look.data() || this.isAdding()) {
      return;
    }

    this.isAdding.set(true);

    // Leaving "Put them in" or a quick tick can still be on its way.
    if (this.choosing && !(await this.choosing)) {
      this.isAdding.set(false);
      return;
    }

    let choice: { version: number; groups: string[]; count: number };

    try {
      choice = await this.whatToAdd(isNotNow);
    } catch (error) {
      this.toasts.error(`Nothing was added. ${ApiProblem.from(error).detail}`);
      this.isAdding.set(false);
      return;
    }

    const { version, groups, count } = choice;

    // Stays busy without an answer, so that a second press can't add them twice.
    await this.actions.run({
      doing: isNotNow ? 'watching the folder' : 'adding your models',
      notDone: 'Nothing was added.',
      send: (key) =>
        this.api.post('/api/v1/imports/folders/{folder_id}/first-look/add', {
          path: { folder_id: this.folderId() },
          body: { version, groups },
          idempotencyKey: key,
        }),
      done: () => {
        this.isAdding.set(false);
        void this.router.navigateByUrl(isNotNow ? '/folders' : '/');

        return {
          text: isNotNow
            ? 'The folder is watched. Its files wait in All imports.'
            : `Adding ${count} ${count === 1 ? 'model' : 'models'}`,
        };
      },
      refused: () => {
        this.isAdding.set(false);
        this.look.reload();
      },
    });
  }

  /** The ticks as the server has them now, also when the reload after them doesn't arrive. */
  private showSaved({ groups = [] }: { groups?: GroupChoice[] }): void {
    this.look.change((look) => ({
      ...look,
      groups: {
        ...look.groups,
        items: look.groups.items.map((one) => {
          const isTicked = groups.find(({ key }) => key === one.key)?.is_ticked;

          return isTicked === undefined || isTicked === null
            ? one
            : { ...one, is_ticked: isTicked };
        }),
      },
    }));
  }

  private read(query: { limit: number; offset?: number }): Promise<FirstLook> {
    return firstValueFrom(
      this.api.get('/api/v1/imports/folders/{folder_id}/first-look', {
        path: { folder_id: this.folderId() },
        query,
      }),
    );
  }

  /** The version and the ticked models as the server has them now. */
  private async whatToAdd(
    isNotNow: boolean,
  ): Promise<{ version: number; groups: string[]; count: number }> {
    const first = await this.read({ limit: isNotNow ? 1 : MOST });
    const all = [...first.groups.items];

    for (let offset = MOST; !isNotNow && offset < first.groups.total; offset += MOST) {
      all.push(...(await this.read({ limit: MOST, offset })).groups.items);
    }

    const ticked = all.filter(
      (group) => group.is_ticked && (group.standing === 'ready' || group.standing === 'unsure'),
    );

    return {
      version: first.version,
      groups: isNotNow ? [] : ticked.map((group) => group.key),
      count: first.ready_to_add,
    };
  }

  /** One at a time, each with the newest version. True when it and those before it worked. */
  private choose(choices: {
    collection?: string | null;
    groups?: GroupChoice[];
  }): Promise<boolean> {
    const before = this.choosing ?? Promise.resolve(true);
    const chosen = before.then(async (wereSaved) => (await this.save(choices)) && wereSaved);

    this.choosing = chosen;
    void chosen.then(() => {
      if (this.choosing === chosen) {
        this.choosing = null;
      }
    });

    return chosen;
  }

  private async save(choices: {
    collection?: string | null;
    groups?: GroupChoice[];
  }): Promise<boolean> {
    let version: number;

    try {
      version = (await this.read({ limit: 1 })).version;
    } catch (error) {
      // Nothing was sent yet.
      this.toasts.error(`Your choice isn’t saved. ${ApiProblem.from(error).detail}`);
      return false;
    }

    const outcome = await this.actions.run({
      doing: 'saving your choice',
      notDone: 'Your choice isn’t saved.',
      send: (key) =>
        this.api.patch('/api/v1/imports/folders/{folder_id}/first-look', {
          path: { folder_id: this.folderId() },
          body: { version, groups: [], ...choices },
          idempotencyKey: key,
        }),
      done: () => {
        this.showSaved(choices);
        this.look.reload();
      },
      refused: () => this.look.reload(),
    });

    return outcome === 'done';
  }
}
