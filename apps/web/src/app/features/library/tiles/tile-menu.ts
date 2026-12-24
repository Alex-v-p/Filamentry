/** "…" on a tile or row, and press and hold on a phone: boards G43.5 and G46. */
import { Injectable, inject } from '@angular/core';

import { Connection } from '../../../core/shell/connection';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { CollectionDialogs } from '../collections/collection-dialogs';
import { libraryLinks } from '../data/library-links';
import type { LibraryPlace, ModelSummary } from '../data/library-types';
import type { LibrarySelection } from '../select/library-selection';
import { TagDialog } from '../tags/tag-dialog';
import { ModelActions } from './model-actions';

export interface TileMenuContext {
  place: LibraryPlace['kind'];

  /** Null where nothing can be selected. */
  selection: LibrarySelection | null;
}

const OFFLINE = 'Needs a connection';

@Injectable({ providedIn: 'root' })
export class TileMenu {
  private readonly surfaces = inject(Surfaces);

  private readonly connection = inject(Connection);

  private readonly actions = inject(ModelActions);

  private readonly collections = inject(CollectionDialogs);

  private readonly tags = inject(TagDialog);

  open(model: ModelSummary, origin: HTMLElement, context: TileMenuContext): void {
    openMenu(this.surfaces, {
      title: `More for ${model.name}`,
      heading: model.name,
      origin,
      entries: this.entries(model, origin, context),
    });
  }

  entries(model: ModelSummary, origin: HTMLElement, context: TileMenuContext): MenuEntry[] {
    // Saving without a connection isn't offered; the banner and this line say why.
    const offline = this.connection.isOffline() ? OFFLINE : undefined;
    const isPrinted = model.print_count > 0;
    const printLink = isPrinted
      ? libraryLinks.printAgain(model.id)
      : libraryLinks.planPrint(model.id);
    const noFile = model.standing.has_file ? undefined : 'No file saved yet';
    const { selection } = context;

    return [
      { text: 'Open', icon: 'lib', link: libraryLinks.model(model.id) },
      ...(printLink && model.standing.needed_parts <= 1
        ? [
            {
              text: isPrinted ? 'Print again' : 'Plan a print',
              icon: 'printer' as const,
              link: printLink,
            },
          ]
        : []),
      'separator',
      {
        text: model.favourite ? 'Remove from favourites' : 'Add to favourites',
        icon: 'star',
        unavailable: offline,
        run: () => this.actions.setFavourite(model, !model.favourite, context.place, origin),
      },
      {
        text: 'Add to collection',
        icon: 'folder',
        unavailable: offline,
        run: () => this.collections.addToCollection([model.id], origin),
      },
      {
        text: 'Edit tags',
        icon: 'edit',
        unavailable: offline,
        run: () => this.tags.open([model.id], origin),
      },
      { text: 'Copy link', icon: 'link', run: () => void this.actions.copyLink(model) },
      {
        text: 'Download files',
        icon: 'file',
        unavailable: noFile ?? offline,
        run: () => this.actions.download(model),
      },
      ...(selection
        ? [
            {
              text: 'Select',
              icon: 'check' as const,
              unavailable: offline,
              run: () => selection.toggle(model.id, [model.id]),
            },
          ]
        : []),
      'separator',
      {
        text: 'Archive',
        icon: 'reset',
        unavailable: offline,
        run: () => this.actions.archive(model, origin),
      },
    ];
  }
}
