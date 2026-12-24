import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions } from '../../../core/saves/save-actions';
import { Surfaces, confirmDelete } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { filamentLinks } from '../data/filament-links';
import type { ObstacleOut, SpoolRef } from '../data/filament-types';
import { SpoolChanges, UndoResult } from './spool-changes';
import { openUseAgainDialog } from './use-again-dialog';
import { roundedGrams } from '../text/amount-text';

type UsedUpResult = components['schemas']['UsedUpResult'];

/** Why a spool can't be marked as used up now (H14, H15.12, H18.10). */
export function usedUpReason(obstacle: ObstacleOut): string {
  const print = obstacle.print_label ?? 'the print';

  switch (obstacle.obstacle) {
    case 'open_reservations':
      return `${reservedText(obstacle)}. Make a plan without it first.`;
    case 'print_running':
      return 'It’s printing now.';
    case 'print_not_confirmed':
      return `Confirm ${print} first.`;
    case 'grams_unknown':
      return `How much ${print} used is unknown. Weigh the spool, or enter the grams first.`;
  }
}

/** "150 g is reserved for plate 06" */
function reservedText({ reserved_g: grams, plates }: ObstacleOut): string {
  const amount = grams ? roundedGrams(grams, 'reserved') : 'Filament';

  return plates?.length
    ? `${amount} is reserved for ${plates.join(' and ')}`
    : `${amount} is reserved`;
}

/** "Black D is used up, slot 4 is empty", "3 spools are used up". */
export function usedUpText(spools: readonly SpoolRef[], result: UsedUpResult | null): string {
  if (spools.length > 1) {
    return `${spools.length} spools are used up`;
  }

  const label = spools[0].label;
  const left = result?.spools[0]?.left;

  if (!left) {
    return `${label} is used up`;
  }

  const place = left.slot_kind === 'feeder' ? `slot ${left.channel}` : 'the spool holder';

  return `${label} is used up, ${place} is empty`;
}

/** Said after Undo only when a spool couldn't go back into its slot. */
function backNotInSlot(result: UndoResult | null): string | null {
  const stayedOut = result?.back_in_slot.filter((one) => !one.is_back) ?? [];

  return stayedOut.length
    ? stayedOut.map((one) => `${one.spool.label} is back, not in a slot`).join('. ')
    : null;
}

/**
 * "Mark as used up" and "Use again", with their toasts, Undo and the question for a taken name.
 * Each resolves to true once saved, so the caller knows to read again.
 */
@Injectable({ providedIn: 'root' })
export class UsedUp {
  private readonly api = inject(ApiClient);

  private readonly saveActions = inject(SaveActions);

  private readonly changes = inject(SpoolChanges);

  private readonly toasts = inject(Toasts);

  private readonly surfaces = inject(Surfaces);

  private readonly router = inject(Router);

  /** One request for all of them, all or nothing. */
  mark(spools: readonly SpoolRef[]): Promise<boolean> {
    const names = spools.length === 1 ? spools[0].label : `${spools.length} spools`;

    return new Promise((resolve) => {
      void this.saveActions.run<UsedUpResult>({
        doing: `marking ${names} as used up`,
        notDone: `${names} isn’t marked as used up.`,
        send: (idempotencyKey) =>
          this.api.post('/api/v1/filament/used-up', {
            body: { spool_ids: spools.map((spool) => spool.id) },
            idempotencyKey,
          }),
        refused: () => resolve(false),
        done: (result) => {
          this.changes.changed();
          resolve(true);

          const text = usedUpText(spools, result);
          const eventId = result?.event_id;

          return {
            text,
            undo: eventId ? this.changes.undo(eventId, text, backNotInSlot) : undefined,
          };
        },
      });
    });
  }

  /** Back with its last grams. Asks for another name first when its own is taken by now. */
  async useAgain(spool: SpoolRef): Promise<boolean> {
    if (await this.isNameTaken(spool)) {
      const dialog = openUseAgainDialog(this.surfaces, { spool });

      return (await dialog.closed) === true;
    }

    return new Promise((resolve) => {
      void this.saveActions.run({
        doing: `using ${spool.label} again`,
        notDone: `${spool.label} isn’t in use again.`,
        send: (idempotencyKey) =>
          this.api.post('/api/v1/filament/spools/{spool_id}/use-again', {
            path: { spool_id: spool.id },
            body: {},
            idempotencyKey,
          }),
        refused: () => resolve(false),
        done: () => {
          this.changes.changed();
          this.announceUseAgain(spool.id, spool.label);
          resolve(true);
        },
      });
    });
  }

  /** Asks first: it can't be undone (H18.11). Only for a spool that no print used. */
  deleteForGood(spool: SpoolRef, origin?: HTMLElement): void {
    const deleted = (): void => {
      this.changes.changed();
      this.toasts.success(`${spool.label} deleted`);
      void this.router.navigate([filamentLinks.filament], { queryParams: { usedup: '1' } });
    };

    const dialog = confirmDelete(this.surfaces, {
      title: `Delete ${spool.label}?`,
      names: [],
      consequence: 'It has no prints. Its weighings go too. This can’t be undone.',
      keep: 'Keep spool',
      delete: `Delete ${spool.label}`,
      run: (idempotencyKey) =>
        this.api.delete('/api/v1/filament/spools/{spool_id}', {
          path: { spool_id: spool.id },
          idempotencyKey,
        }),
      stillThere: `${spool.label} is still there.`,
      deletedLater: deleted,
      origin,
    });

    void dialog.closed.then((isDeleted) => {
      if (isDeleted) {
        deleted();
      }
    });
  }

  /** Weigh stands in the message, so it has no Undo. */
  announceUseAgain(spoolId: string, label: string): void {
    const link = filamentLinks.weigh(spoolId);

    this.toasts.success(`${label} is in use again. Weigh it before you plan with it.`, {
      action: {
        label: 'Weigh',
        run: () => void this.router.navigate([link.path], { queryParams: link.query }),
      },
    });
  }

  private async isNameTaken(spool: SpoolRef): Promise<boolean> {
    try {
      const found = await firstValueFrom(
        this.api.get('/api/v1/spools', { query: { text: spool.label, limit: 200 } }),
      );
      const wanted = spool.label.toLocaleLowerCase('nl');

      return found.items.some(
        (other) => other.id !== spool.id && other.label.toLocaleLowerCase('nl') === wanted,
      );
    } catch {
      // Without an answer the save itself says what is wrong.
      return false;
    }
  }
}
