import { DOCUMENT } from '@angular/common';
import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';
import { map } from 'rxjs';

import { aiLinks } from '../../../core/ai/ai-links';
import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { randomId } from '../../../core/api/random-id';
import { SessionCache } from '../../../core/data/session-cache';
import { PendingSaves } from '../../../core/saves/pending-saves';
import { SaveActions } from '../../../core/saves/save-actions';
import { TabStorage } from '../../../core/saves/tab-storage';
import { Toasts } from '../../../shared/ui/toast/toasts';
import { LibraryStore } from '../../library/data/library-store';

export type LibraryChange = components['schemas']['LibraryChangeOut'];

export function undecided(change: LibraryChange): boolean {
  return change.state === 'open' || change.state === 'saving';
}

@Injectable({ providedIn: 'root' })
export class ChangeActions {
  private readonly api = inject(ApiClient);
  private readonly document = inject(DOCUMENT);
  private readonly router = inject(Router);
  private readonly storage = inject(TabStorage);
  private readonly pending = inject(PendingSaves);
  private readonly actions = inject(SaveActions);
  private readonly toasts = inject(Toasts);
  private readonly library = inject(LibraryStore);
  private readonly panels = new Map<string, string>();

  constructor() {
    inject(SessionCache).register(() => this.panels.clear());
  }

  read(id: string) {
    return this.api.get('/api/v1/ai/changes/{change_id}', { path: { change_id: id } });
  }

  /** Reuse the panel after a reload or Open again. No heartbeat or tab-close handler. */
  open(id: string) {
    const key = panelKey(id);
    const navigation = this.document.defaultView?.performance.getEntriesByType('navigation')[0];
    const reloading = (navigation as PerformanceNavigationTiming | undefined)?.type === 'reload';
    const kept = reloading ? this.storage.read('filamentry.draft.', key) : null;
    const panelId = this.panels.get(id) ?? (typeof kept === 'string' ? kept : randomId());
    this.panels.set(id, panelId);
    this.storage.keep('filamentry.draft.', key, panelId);

    const opened = this.pending.start({
      send: (idempotencyKey) =>
        this.api.post('/api/v1/ai/changes/{change_id}/panels/open', {
          path: { change_id: id },
          body: { panel_id: panelId },
          idempotencyKey,
        }),
      readSaved: () => this.read(id),
    });
    void opened.send();

    // A close must not overtake its open on a slow connection.
    return async () => {
      this.forgetPanel(id);
      const result = await opened.ended;

      if (result.kind !== 'done' || !result.saved || !undecided(result.saved)) {
        return;
      }

      const close = this.pending.start({
        send: (idempotencyKey) =>
          this.api.post('/api/v1/ai/changes/{change_id}/panels/close', {
            path: { change_id: id },
            body: { panel_id: panelId },
            idempotencyKey,
          }),
      });
      await close.send();
    };
  }

  accepted(change: LibraryChange, created: boolean, stillOpen: boolean): void {
    this.forgetPanel(change.id);
    this.library.refresh();
    this.library.refreshContents();

    const collection = created && change.collection;

    if (collection) {
      void this.router.navigateByUrl(aiLinks.collection(collection.id), { replaceUrl: stillOpen });
    } else if (stillOpen) {
      this.dismiss();
    }

    const text = collection ? `“${collection.name}” created` : 'Library updated';

    this.toasts.success(text, {
      action: { label: 'Undo', run: () => this.undo(change, !!collection) },
    });
  }

  dismiss(): void {
    void this.router.navigateByUrl(aiLinks.answer(this.router, null), { replaceUrl: true });
  }

  turnDown(change: LibraryChange, done: () => void, refused: () => void) {
    return this.actions.run({
      doing: 'turning down the change',
      notDone: 'The change wasn’t turned down.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/ai/changes/{change_id}/turn-down', {
          path: { change_id: change.id },
          idempotencyKey,
        }),
      done: () => {
        this.forgetPanel(change.id);
        done();
        return { text: 'Nothing changed' };
      },
      refused,
    });
  }

  private forgetPanel(id: string): void {
    this.panels.delete(id);
    this.storage.forget('filamentry.draft.', panelKey(id));
  }

  private undo(change: LibraryChange, created: boolean): void {
    void this.actions.run({
      doing: 'undoing the library change',
      notDone: 'Couldn’t undo this.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/ai/changes/{change_id}/undo', {
          path: { change_id: change.id },
          idempotencyKey,
        }),
      readStored: () =>
        this.read(change.id).pipe(
          map((current) => ({
            change: current,
            kept: created && current.collection ? [current.collection] : [],
          })),
        ),
      done: (result) => {
        this.library.refresh();
        this.library.refreshContents();

        if (result?.kept.length) {
          return { text: `Undone. Kept ${result.kept.map((item) => item.name).join(', ')}.` };
        }

        if (created && change.collection && result?.change.collection === null) {
          const address = aiLinks.collection(change.collection.id);

          if (this.router.url.split('?')[0] === address) {
            void this.router.navigateByUrl(aiLinks.library, { replaceUrl: true });
          }
        }

        return { text: 'Undone' };
      },
    });
  }
}

function panelKey(id: string): string {
  return `ai-panel-${id}`;
}
