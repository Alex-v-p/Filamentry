/** What the owner can do with one print of the history (M2.4). */
import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';
import { firstValueFrom, switchMap } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions } from '../../../core/saves/save-actions';
import { Connection } from '../../../core/shell/connection';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { formatWhen } from '../../../shared/ui/numbers';
import { MenuEntry, Surfaces, confirmDelete, openMenu } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { modelLinks } from '../data/model-links';
import type { ModelStore } from '../data/model-store';
import type { HistoryRow } from './history-values';

type Attempt = components['schemas']['AttemptView'];

@Injectable({ providedIn: 'root' })
export class PrintActions {
  private readonly api = inject(ApiClient);

  private readonly actions = inject(SaveActions);

  private readonly connection = inject(Connection);

  private readonly results = inject(PrintResultForms);

  private readonly router = inject(Router);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private isOpening = false;

  /**
   * The library doesn't know who logged a print, so that is asked first: only one that was logged
   * by hand can be removed. Without an answer the menu opens without that item.
   */
  async openMenu(store: ModelStore, row: HistoryRow, origin: HTMLElement): Promise<void> {
    if (this.isOpening) {
      return;
    }

    this.isOpening = true;

    const attempt = this.connection.isOffline() ? null : await this.read(row.print.attempt_id!);

    this.isOpening = false;

    if (!origin.isConnected) {
      return;
    }

    openMenu(this.surfaces, {
      title: `More for ${printName(row)}`,
      origin,
      entries: this.entries(store, row, attempt, origin),
    });
  }

  private entries(
    store: ModelStore,
    row: HistoryRow,
    attempt: Attempt | null,
    origin: HTMLElement,
  ): MenuEntry[] {
    const modelId = store.modelId()!;
    const printId = row.print.attempt_id!;
    const offline = this.connection.isOffline() ? 'No connection.' : undefined;
    const entries: MenuEntry[] = [
      { text: 'Show details', link: modelLinks.print(modelId, printId) },
    ];
    const page = store.data();

    // With several parts the server names no button: the parts are chosen first (Q21).
    if (page?.can['print_again'] === 'several_parts') {
      entries.push({
        text: 'Print again',
        unavailable: offline,
        run: () => void this.router.navigate(...modelLinks.planParts(modelId)),
      });
    } else if (page?.button) {
      entries.push({
        text: 'Print again',
        unavailable: offline ?? (page.can['print_again'] ? 'Not possible now.' : undefined),
        run: () =>
          void this.router.navigate([modelLinks.printAgain(modelId)], {
            queryParams: row.revisions[0] ? { rev: row.revisions[0].id } : {},
          }),
      });
    }

    if (row.print.outcome === 'unknown') {
      entries.push({
        text: 'Confirm the print',
        unavailable: offline,
        run: () => void this.confirm(store, printId, origin),
      });
    } else {
      entries.push({
        text: 'Change this print',
        unavailable: offline,
        run: () => void this.router.navigate([modelLinks.printEdit(modelId, printId)]),
      });
    }

    if (attempt && canRemove(attempt)) {
      entries.push('separator', {
        text: 'Remove from history',
        danger: true,
        unavailable: offline,
        run: () => void this.remove(store, row, origin),
      });
    }

    return entries;
  }

  async confirm(store: ModelStore, printId: string, origin: HTMLElement): Promise<void> {
    await this.results.open({ use: 'confirm', printId }, origin);
    store.reload();
  }

  /** M36.22. The print is hidden, so it can be put back. */
  async remove(store: ModelStore, row: HistoryRow, origin: HTMLElement): Promise<void> {
    const printId = row.print.attempt_id!;
    const name = printName(row);

    const isRemoved = await confirmDelete(this.surfaces, {
      title: `Remove ${name}?`,
      names: [],
      consequence: consequenceOf(store, row),
      keep: 'Keep print',
      delete: 'Remove print',
      mayBeGone: 'The print may be removed.',
      stillThere: 'The print is still there.',
      origin,
      run: (idempotencyKey) =>
        this.readAttempt(printId).pipe(
          switchMap(({ version }) =>
            this.api.post('/api/v1/printer/attempts/{attempt_id}/remove', {
              path: { attempt_id: printId },
              body: { version },
              idempotencyKey,
            }),
          ),
        ),
      deletedLater: () => this.sayRemoved(store, printId, name),
    }).closed;

    if (isRemoved) {
      this.sayRemoved(store, printId, name);
    }
  }

  private sayRemoved(store: ModelStore, printId: string, name: string): void {
    store.reload();
    this.toasts.success('Print removed', {
      action: { label: 'Undo', run: () => void this.putBack(store, printId, name) },
    });
  }

  private putBack(store: ModelStore, printId: string, name: string): Promise<unknown> {
    return this.actions.run({
      doing: `putting back ${name}`,
      notDone: 'Couldn’t undo this.',
      send: (idempotencyKey) =>
        this.readAttempt(printId).pipe(
          switchMap(({ version }) =>
            this.api.post('/api/v1/printer/attempts/{attempt_id}/put-back', {
              path: { attempt_id: printId },
              body: { version },
              idempotencyKey,
            }),
          ),
        ),
      done: () => {
        store.reload();

        return { text: 'Print put back' };
      },
    });
  }

  private readAttempt(printId: string) {
    return this.api.get('/api/v1/printer/attempts/{attempt_id}', {
      path: { attempt_id: printId },
    });
  }

  private async read(printId: string): Promise<Attempt | null> {
    try {
      return await firstValueFrom(this.readAttempt(printId));
    } catch {
      return null;
    }
  }
}

/** A print that the printer reported can only be changed. */
export function canRemove(attempt: Pick<Attempt, 'origin'>): boolean {
  return attempt.origin === 'manual';
}

function printName({ print }: HistoryRow): string {
  const day = formatWhen(print.finished_at, Date.now())?.text;

  return day ? `the print of ${day}` : 'this print';
}

/** Only what is sure: whether the spool was weighed since isn't known here. */
function consequenceOf(store: ModelStore, { print }: HistoryRow): string {
  const revision = store
    .data()
    ?.revisions.find((one) => one.fit !== null && one.fit.attempt_id === print.attempt_id);
  const sentences = ['It leaves the history and the totals.'];

  if (print.grams !== null || print.plate_grams !== null) {
    sentences.push('Its grams go back to the spool, unless you weighed that since.');
  }

  if (revision) {
    sentences.push(
      `Revision ${revision.label} goes back to “Not checked”, because this print gave the result.`,
    );
  }

  return [...sentences, 'You can put it back afterwards.'].join(' ');
}
