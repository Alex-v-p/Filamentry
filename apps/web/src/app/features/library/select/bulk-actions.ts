/**
 * One change of several models: one request with one key and one entry in Activity. This says what
 * it did, offers Undo, and lists the models when only some could be changed.
 */
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, of, throwError } from 'rxjs';

import type { components } from '../../../core/api/generated/api';
import { ApiProblem } from '../../../core/api/problem';
import { SaveActions } from '../../../core/saves/save-actions';
import { REQUEST_CLOSED, provenRefusal } from '../../../core/saves/save-rules';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { DeviceCopy } from '../data/device-copy';
import { LibraryChanges } from '../tags/library-changes';
import { BulkItemAnswer, BulkKind, doneText, modelsText, partlyTitle } from './bulk-words';
import { PartlyDoneData, PartlyDoneDialog } from './partly-done-dialog';

export type BulkAnswer = components['schemas']['BulkAnswer'];

export interface BulkChange {
  action: BulkKind;

  modelIds: readonly string[];

  send: (modelIds: string[], idempotencyKey: string) => Observable<BulkAnswer>;

  /** The models that really changed, such as to take archived ones out of the selection. */
  changed?: (modelIds: string[]) => void;

  /** What the tries before this one did, when this is "Try again". */
  earlier?: BulkTries;
}

/** One action over all its tries: every model with its latest result, and what Undo takes. */
export interface BulkTries {
  items: readonly BulkItemAnswer[];

  eventIds: readonly string[];

  /** How many models really changed; 0 means there is nothing to say or undo. */
  changed: number;
}

function withAnswer(earlier: BulkTries | undefined, answer: BulkAnswer): BulkTries {
  const latest = new Map(answer.items.map((item) => [item.id, item]));
  const before = earlier?.items ?? [];
  const asked = new Set(before.map((item) => item.id));
  const items = [
    ...before.map((item) => latest.get(item.id) ?? item),
    ...answer.items.filter((item) => !asked.has(item.id)),
  ];
  const eventIds = [...(earlier?.eventIds ?? []), ...(answer.event_id ? [answer.event_id] : [])];

  return { items, eventIds, changed: (earlier?.changed ?? 0) + answer.changed };
}

/** Refusals that mean the model isn't in the library any more. */
const GONE_CODES = new Set(['not_found', 'model_archived']);

@Injectable({ providedIn: 'root' })
export class BulkActions {
  private readonly saves = inject(SaveActions);

  private readonly toasts = inject(Toasts);

  private readonly surfaces = inject(Surfaces);

  private readonly changes = inject(LibraryChanges);

  private readonly deviceCopy = inject(DeviceCopy);

  /** For an action without a form: the star, the archive and "Try again". */
  run(change: BulkChange): void {
    const modelIds = [...change.modelIds];
    const { earlier } = change;

    void this.saves.run<BulkAnswer | ApiProblem>({
      doing: `changing ${modelsText(modelIds.length)}`,
      // The same change of the same models, whatever their number.
      subject: JSON.stringify([change.action, modelIds]),
      notDone: earlier ? 'The other models aren’t changed.' : 'The models aren’t changed.',
      send: (key) => {
        const sent = change.send(modelIds, key);

        return earlier ? sent.pipe(catchError((error) => this.refusedRetry(error))) : sent;
      },
      readStored: (result) => of(result as unknown as BulkAnswer),
      done: (answer) => {
        if (answer instanceof ApiProblem) {
          this.showPartly(change, earlier!, answer.detail);
        } else if (answer) {
          this.report(change, answer);
        } else {
          this.changes.changed();
        }
      },
      // Only a refusal that was looked up later gets here for a retry: it mustn't open a dialog by
      // itself, and its "Try again" would leave the earlier tries behind.
      refusedAction: earlier && {
        label: 'Show models',
        run: () => this.showPartly(change, earlier),
      },
    });
  }

  /**
   * A retry that is refused as a whole goes back to the dialog, so that the message with Undo for
   * the earlier tries is never offered while another try can still follow.
   */
  private refusedRetry(error: unknown): Observable<ApiProblem> {
    const problem = ApiProblem.from(error);
    const refusal = provenRefusal(problem, true);
    const isRefused = !!refusal && problem.code !== REQUEST_CLOSED;

    return isRefused ? of(problem) : throwError(() => error);
  }

  /**
   * After the answer, also the one of a form that closed by itself. While some models aren't done
   * only the dialog shows; the message comes when it is left, or when "Try again" did them all.
   */
  report(change: BulkChange, answer: BulkAnswer): void {
    const doneIds = answer.items.filter((item) => item.state === 'done').map((item) => item.id);

    if (change.action.kind === 'archive') {
      doneIds.forEach((id) => this.deviceCopy.drop(id));
    }

    change.changed?.(doneIds);
    this.changes.markGone(
      answer.items
        .filter((item) => GONE_CODES.has(item.problem?.code ?? ''))
        .map((item) => item.id),
    );
    this.changes.changed();

    const tries = withAnswer(change.earlier, answer);

    if (tries.items.some((item) => item.state !== 'done')) {
      this.showPartly(change, tries);
      return;
    }

    // At the first go the server says how many it changed; else every model that is done counts.
    this.announce(change.action, tries, change.earlier ? tries.items.length : answer.changed);
  }

  private announce(action: BulkKind, tries: BulkTries, count = doneItems(tries).length): void {
    const firstName = doneItems(tries)[0]?.name ?? null;
    const text = doneText(action, tries.changed ? count : 0, firstName);
    const eventIds = [...tries.eventIds];

    if (!text) {
      return;
    }

    this.toasts.success(text, {
      action: eventIds.length
        ? { label: 'Undo', run: () => this.changes.undoSeveral(eventIds) }
        : undefined,
    });
  }

  private showPartly(change: BulkChange, tries: BulkTries, reason?: string): void {
    let isTryingAgain = false;

    const dialog = this.surfaces.open<PartlyDoneDialog, PartlyDoneData>(PartlyDoneDialog, {
      kind: 'dialog',
      title: partlyTitle(change.action, doneItems(tries).length, tries.items.length),
      data: {
        action: change.action,
        items: tries.items,
        reason,
        retry: (modelIds) => {
          isTryingAgain = true;
          this.run({ ...change, modelIds, earlier: tries });
        },
      },
    });

    // "Leave it" or Escape: the message for what is done.
    void dialog.closed.then(() => {
      if (!isTryingAgain) {
        this.announce(change.action, tries);
      }
    });
  }
}

function doneItems(tries: BulkTries): BulkItemAnswer[] {
  return tries.items.filter((item) => item.state === 'done');
}
