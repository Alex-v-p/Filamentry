/** What a tile and its menu change: the star, the link, the files and the archive. */
import { DOCUMENT } from '@angular/common';
import { Injectable, inject } from '@angular/core';
import { of } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { readItemAnswers } from '../../../core/saves/item-answers';
import { SaveAction, SaveActions } from '../../../core/saves/save-actions';
import { Clipboard } from '../../../shared/ui/feedback';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { CannotDelete, CannotDeleteData } from '../../archived/cannot-delete';
import { DeviceCopy } from '../data/device-copy';
import { libraryLinks } from '../data/library-links';
import { LibraryStore } from '../data/library-store';
import type { LibraryPlace, ModelSummary } from '../data/library-types';

@Injectable({ providedIn: 'root' })
export class ModelActions {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly toasts = inject(Toasts);

  private readonly surfaces = inject(Surfaces);

  private readonly clipboard = inject(Clipboard);

  private readonly store = inject(LibraryStore);

  private readonly deviceCopy = inject(DeviceCopy);

  private readonly document = inject(DOCUMENT);

  /**
   * The star turns at once and is saved behind it. It stores a state, not a switch, so two quick
   * clicks end in the last state. On Favourites a model that lost its star leaves the list.
   */
  setFavourite(
    model: ModelSummary,
    favourite: boolean,
    place: LibraryPlace['kind'],
    about: HTMLElement,
  ): void {
    void this.saves.run(this.favouriteAction(model, favourite, place, about));
  }

  private favouriteAction(
    model: ModelSummary,
    favourite: boolean,
    place: LibraryPlace['kind'],
    about: HTMLElement,
  ): SaveAction<unknown> {
    let putBack: (() => void) | null = null;

    return {
      doing: `the star of ${model.name}`,
      notDone: 'The star wasn’t saved.',
      about,
      send: (idempotencyKey) => {
        if (!favourite && place === 'favourites') {
          putBack = this.store.remove(model.id);
        } else {
          this.store.patch(model.id, { favourite });
        }

        return this.api.put('/api/v1/library/models/{model_id}/favourite', {
          path: { model_id: model.id },
          body: { favourite },
          idempotencyKey,
        });
      },
      readStored: () => of({ favourite }),
      refused: () => {
        putBack?.();
        this.store.patch(model.id, { favourite: !favourite });
      },
      done: () => {
        this.store.refreshContents();

        return {
          text: favourite ? 'Added to favourites' : 'Removed from favourites',
          undo: {
            ...this.favouriteAction(model, !favourite, place, about),
            send: (idempotencyKey) => {
              putBack?.();
              this.store.patch(model.id, { favourite: !favourite });

              return this.api.put('/api/v1/library/models/{model_id}/favourite', {
                path: { model_id: model.id },
                body: { favourite: !favourite },
                idempotencyKey,
              });
            },
          },
        };
      },
    };
  }

  /** Archiving asks nothing and can be undone; one that prints now is refused. */
  archive(model: ModelSummary, about: HTMLElement): void {
    void this.saves.run(this.archiveAction(model, true, about));
  }

  private archiveAction(
    model: ModelSummary,
    archived: boolean,
    about: HTMLElement,
    putBack: () => void = () => undefined,
  ): SaveAction<unknown> {
    let restore = putBack;
    const doing = `${archived ? 'archiving' : 'putting back'} ${model.name}`;

    return {
      doing,
      notDone: archived ? `${model.name} isn’t archived.` : `${model.name} isn’t put back.`,
      about,
      send: (idempotencyKey) =>
        this.api.post('/api/v1/catalogue/archive', {
          body: { model_ids: [model.id], archived },
          idempotencyKey,
        }),
      readStored: (result) => of(result),
      done: (result) => {
        const refusal = readItemAnswers(result)?.failed[0];

        // The plan's refusal comes with the way to the plan (G43.7).
        if (refusal?.problem.code === 'planned') {
          this.surfaces.open<CannotDelete, CannotDeleteData>(CannotDelete, {
            kind: 'dialog',
            title: `${model.name} can’t be archived yet`,
            origin: about,
            data: { reason: refusal.problem.detail, isPlanned: true },
          });

          return;
        }

        if (refusal) {
          // The subject lets a later success of the same action take this error away.
          this.toasts.error(refusal.problem.detail, { about, subject: doing });

          return;
        }

        if (archived) {
          restore = this.store.remove(model.id);
          this.deviceCopy.drop(model.id);
        } else {
          restore();
        }

        this.store.refreshContents();

        return {
          text: archived ? `${model.name} archived` : `${model.name} put back`,
          undo: archived ? this.archiveAction(model, false, about, restore) : undefined,
        };
      },
    };
  }

  async copyLink(model: ModelSummary): Promise<void> {
    const address = new URL(libraryLinks.model(model.id), this.document.baseURI).href;

    if (await this.clipboard.write(address)) {
      this.toasts.success('Link copied');
    } else {
      // The browser only copies over https: the address is shown to copy by hand.
      this.document.defaultView?.prompt('Copy this address', address);
    }
  }

  /** One file as it is, several as a zip: the server decides. */
  download(model: ModelSummary): void {
    const link = this.document.createElement('a');

    link.href = `/api/v1/library/models/${model.id}/download`;
    link.download = '';
    link.click();
    this.toasts.success('Download started');
  }
}
