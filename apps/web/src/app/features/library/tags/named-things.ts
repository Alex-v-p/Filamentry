/**
 * Tags, other names and collections: the words and requests of "…" on one of them (boards G50 and
 * G54). The collection menu of the contents list and the page "Tags and names" use the same.
 */
import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, map } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { Surfaces } from '../../../shared/ui/surface';
import { modelsText } from '../select/bulk-words';
import { LibraryChanges } from './library-changes';
import { openMergeDialog } from './merge-dialog';
import { openNameDialog } from './name-dialog';
import { LONGEST_TAG, TAG_TOO_LONG } from './tag-suggestions';
import type { Existing } from './name-form';

export type NamedKind = 'tag' | 'collection';

export interface NamedThing {
  id: string;

  name: string;

  version: number;

  models: number;
}

/** The words and addresses of the two kinds that are renamed, merged and deleted alike. */
const KINDS = {
  tag: {
    title: 'Rename tag',
    what: 'The tag',
    notMerged: 'The tags weren’t merged.',
    mergeTitle: 'Merge tag',
    missing: 'Choose a tag.',
  },
  collection: {
    title: 'Rename collection',
    what: 'The collection',
    notMerged: 'The collections weren’t merged.',
    mergeTitle: 'Merge collection',
    missing: 'Choose a collection.',
  },
} as const;

/** "Tag renamed on 1 model"; without the number when no model was changed. */
function onModels(text: string, models: number | null | undefined): string {
  return models ? `${text} on ${modelsText(models)}` : text;
}

@Injectable({ providedIn: 'root' })
export class NamedThings {
  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly changes = inject(LibraryChanges);

  private readonly router = inject(Router);

  rename(kind: NamedKind, thing: NamedThing, origin?: HTMLElement): void {
    const words = KINDS[kind];

    openNameDialog(
      this.surfaces,
      words.title,
      {
        id: `library-rename-${kind}-${thing.id}`,
        initial: thing.name,
        version: thing.version,
        what: words.what,
        button: 'Rename',
        busyText: 'Saving',
        limit: kind === 'tag' ? { length: LONGEST_TAG, message: TAG_TOO_LONG } : undefined,
        hint: () => (kind === 'tag' ? `Changes it on ${modelsText(thing.models)}.` : ''),
        unsaved: () => 'The new name isn’t saved.',
        send: (name, idempotencyKey, version) =>
          this.sendRename(kind, thing.id, { name, version: version! }, idempotencyKey),
        readCurrent: () => this.readCurrent(kind, thing.id),
        takenText: (existing) => `You already have the ${kind} “${existing.name}”.`,
        taken: {
          isMain: true,
          label: (existing) => `Merge into “${existing.name}”`,
          note: (existing) =>
            kind === 'tag'
              ? `Merging puts “${existing.name}” on every model that has the old tag.`
              : `Merging moves every model to “${existing.name}”.`,
          run: (existing: Existing) => this.mergeInto(kind, thing, existing.id),
        },
        saved: (change, name) =>
          this.changes.report(change, {
            text: (done) =>
              kind === 'tag' ? onModels('Tag renamed', done.models) : `Renamed to “${name}”`,
          }),
        reopen: () => this.rename(kind, thing),
      },
      origin,
    );
  }

  merge(
    kind: NamedKind,
    thing: NamedThing,
    all: readonly NamedThing[],
    origin?: HTMLElement,
  ): void {
    const words = KINDS[kind];
    const options = all
      .filter((other) => other.id !== thing.id)
      .sort((a, b) => b.models - a.models || a.name.localeCompare(b.name, 'nl'))
      .map((other) => ({ value: other.id, text: other.name, detail: modelsText(other.models) }));

    openMergeDialog(
      this.surfaces,
      words.mergeTitle,
      {
        id: `library-merge-${kind}-${thing.id}`,
        label: `Merge “${thing.name}” into`,
        missing: words.missing,
        options,
        consequence: (into) => mergeConsequence(kind, thing, into),
        send: (intoId, idempotencyKey) => this.sendMerge(kind, thing.id, intoId, idempotencyKey),
        saved: (change) =>
          this.changes.report(change, { text: (done) => mergedText(kind, done.models) }),
        reopen: () => this.merge(kind, thing, all),
      },
      origin,
    );
  }

  delete(kind: NamedKind, thing: NamedThing): void {
    this.changes.run({
      doing: `deleting the ${kind} ${thing.name}`,
      notDone: `${thing.name} isn’t deleted.`,
      send: (idempotencyKey) => {
        if (kind === 'tag') {
          return this.api.delete('/api/v1/library/tags/{tag_id}', {
            path: { tag_id: thing.id },
            idempotencyKey,
          });
        }

        return this.api
          .delete('/api/v1/library/collections/{collection_id}', {
            path: { collection_id: thing.id },
            idempotencyKey,
          })
          .pipe(map((change) => this.leave(thing.id, change)));
      },
      text: (change) => {
        if (kind === 'collection') {
          return collectionDeletedText(thing);
        }

        return change.models
          ? `“${thing.name}” taken off ${modelsText(change.models)}`
          : `“${thing.name}” deleted`;
      },
    });
  }

  private mergeInto(kind: NamedKind, thing: NamedThing, intoId: string): void {
    this.changes.run({
      doing: `merging ${thing.name}`,
      notDone: KINDS[kind].notMerged,
      send: (idempotencyKey) => this.sendMerge(kind, thing.id, intoId, idempotencyKey),
      text: (change) => mergedText(kind, change.models),
    });
  }

  private sendRename(
    kind: NamedKind,
    id: string,
    body: { name: string; version: number },
    idempotencyKey: string,
  ) {
    if (kind === 'tag') {
      return this.api.patch('/api/v1/library/tags/{tag_id}', {
        path: { tag_id: id },
        body,
        idempotencyKey,
      });
    }

    return this.api.patch('/api/v1/library/collections/{collection_id}', {
      path: { collection_id: id },
      body,
      idempotencyKey,
    });
  }

  private sendMerge(kind: NamedKind, id: string, intoId: string, idempotencyKey: string) {
    if (kind === 'tag') {
      return this.api.post('/api/v1/library/tags/{tag_id}/merge', {
        path: { tag_id: id },
        body: { into_id: intoId },
        idempotencyKey,
      });
    }

    return this.api
      .post('/api/v1/library/collections/{collection_id}/merge', {
        path: { collection_id: id },
        body: { into_id: intoId },
        idempotencyKey,
      })
      .pipe(map((change) => this.leave(id, change)));
  }

  /** The page of a collection that is gone would have nothing to show. */
  private leave<Result>(collectionId: string, result: Result): Result {
    if (this.router.url.split('?')[0] === `/collections/${collectionId}`) {
      void this.router.navigateByUrl('/');
    }

    return result;
  }

  private readCurrent(kind: NamedKind, id: string) {
    const list: Observable<readonly { id: string; name: string; version: number }[]> =
      kind === 'tag'
        ? this.api.get('/api/v1/library/tags').pipe(map((overview) => overview.tags))
        : this.api.get('/api/v1/library/collections');

    return list.pipe(
      map((all) => {
        const found = all.find((one) => one.id === id)!;

        return { values: { name: found.name }, version: found.version, changedAt: null };
      }),
    );
  }
}

function collectionDeletedText({ name, models }: NamedThing): string {
  if (models === 0) {
    return `${name} deleted`;
  }

  const are = models === 1 ? 'is' : 'are';

  return `${name} deleted. Its ${modelsText(models)} ${are} still here`;
}

function mergedText(kind: NamedKind, models: number | null | undefined): string {
  if (kind === 'tag') {
    return onModels('Tags merged', models);
  }

  return models ? `Collections merged, ${modelsText(models)} moved` : 'Collections merged';
}

function mergeConsequence(kind: NamedKind, thing: NamedThing, into: string): string {
  const count = modelsText(thing.models);
  const one = thing.models === 1;

  if (kind === 'tag') {
    return (
      `${count} ${one ? 'gets' : 'get'} “${into}” instead. A model that has both keeps one. ` +
      `“${thing.name}” goes away.`
    );
  }

  return (
    `${count} ${one ? 'moves' : 'move'} to ${into}. The empty collection “${thing.name}” goes ` +
    `away. A watched folder that adds to ${thing.name} will add to ${into}.`
  );
}
