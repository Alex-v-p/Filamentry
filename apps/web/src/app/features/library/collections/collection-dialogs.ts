/** The collection picker, name dialogs and menu: boards G50, G51. */
import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';

import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { libraryLinks } from '../data/library-links';
import { LibraryStore } from '../data/library-store';
import type { CollectionInfo } from '../data/library-types';
import { modelsText } from '../select/bulk-words';
import type { SelectableModel } from '../select/selected-models';
import { LibraryChanges } from '../tags/library-changes';
import { openNameDialog } from '../tags/name-dialog';
import { NamedThings } from '../tags/named-things';
import { AddModelsData, AddModelsDialog } from './add-models-dialog';
import { CollectionPicker, CollectionPickerData } from './collection-picker';
import { newCollectionForm } from './new-collection';

@Injectable({ providedIn: 'root' })
export class CollectionDialogs {
  private readonly surfaces = inject(Surfaces);

  private readonly store = inject(LibraryStore);

  private readonly named = inject(NamedThings);

  private readonly changes = inject(LibraryChanges);

  private readonly router = inject(Router);

  /** "Add to collection" for these models. `known` are models the caller has read already. */
  addToCollection(
    modelIds: string[],
    origin: HTMLElement,
    known: readonly SelectableModel[] = [],
  ): void {
    const first = [...known, ...this.store.models()].find((model) => model.id === modelIds[0]);
    const isOne = modelIds.length === 1;
    const title = isOne
      ? `Collections for ${first?.name ?? '1 model'}`
      : `Add ${modelsText(modelIds.length)} to a collection`;

    this.surfaces.open<CollectionPicker, CollectionPickerData>(CollectionPicker, {
      kind: 'dialog',
      title,
      origin,
      data: { modelIds, known, reopen: () => this.addToCollection(modelIds, origin, known) },
    });
  }

  /** The plus next to "Collections". */
  create(origin: HTMLElement): void {
    openNameDialog(
      this.surfaces,
      'New collection',
      {
        ...newCollectionForm(
          (name, idempotencyKey) => this.changes.createCollection(name, idempotencyKey),
          (change, name) =>
            this.changes.report(change, {
              text: () => `Collection “${name}” created`,
              action: {
                label: 'Open',
                run: () => void this.router.navigateByUrl(libraryLinks.collection(change.id)),
              },
            }),
          () => this.create(origin),
        ),
        button: 'Create',
        busyText: 'Creating',
      },
      origin,
    );
  }

  /** "…" on a collection. */
  openMenu(collection: CollectionInfo, origin: HTMLElement): void {
    const isOnItsPage = this.router.url.split('?')[0] === libraryLinks.collection(collection.id);
    const others = this.store.contents()?.collections ?? [];
    const entries: MenuEntry[] = [
      isOnItsPage
        ? {
            text: 'Add models',
            icon: 'plus',
            run: () => this.addModels(collection, origin),
          }
        : { text: 'Show its models', icon: 'search', link: libraryLinks.collection(collection.id) },
      {
        text: 'Rename',
        icon: 'edit',
        run: () => this.named.rename('collection', collection, origin),
      },
      {
        text: 'Merge into another collection',
        icon: 'swap',
        unavailable: others.length < 2 ? 'There is no other collection' : undefined,
        run: () => this.named.merge('collection', collection, others, origin),
      },
      'separator',
      {
        text: 'Delete collection',
        hint: 'The models stay',
        icon: 'x',
        danger: true,
        run: () => this.named.delete('collection', collection),
      },
    ];

    openMenu(this.surfaces, { title: `More for ${collection.name}`, origin, entries, width: 290 });
  }

  /** "Add models" on the page of a collection. */
  addModels(collection: { id: string; name: string }, origin?: HTMLElement): void {
    this.surfaces.open<AddModelsDialog, AddModelsData>(AddModelsDialog, {
      kind: 'dialog',
      title: `Add models to ${collection.name}`,
      origin,
      data: { collection, reopen: () => this.addModels(collection) },
    });
  }
}
