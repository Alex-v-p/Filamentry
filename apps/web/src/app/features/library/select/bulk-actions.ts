/**
 * One change of several models: one request with one key and one entry in Activity. This says what
 * it did, offers Undo, and lists the models when only some could be changed.
 */
import { Injectable, inject } from '@angular/core';
import { Observable, of } from 'rxjs';

import type { components } from '../../../core/api/generated/api';
import { SaveActions } from '../../../core/saves/save-actions';
import { Surfaces } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { DeviceCopy } from '../data/device-copy';
import { LibraryChanges } from '../tags/library-changes';
import { BulkKind, doneText, modelsText, partlyTitle } from './bulk-words';
import { PartlyDoneData, PartlyDoneDialog } from './partly-done-dialog';

export type BulkAnswer = components['schemas']['BulkAnswer'];

export interface BulkChange {
  action: BulkKind;

  modelIds: readonly string[];

  send: (modelIds: string[], idempotencyKey: string) => Observable<BulkAnswer>;

  /** The models that really changed, such as to take archived ones out of the selection. */
  changed?: (modelIds: string[]) => void;
}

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

    void this.saves.run<BulkAnswer>({
      doing: `changing ${modelsText(modelIds.length)}`,
      notDone: 'The models aren’t changed.',
      send: (key) => change.send(modelIds, key),
      readStored: (result) => of(result as unknown as BulkAnswer),
      done: (answer) => {
        if (answer) {
          this.report(change, answer);
        } else {
          this.changes.changed();
        }
      },
    });
  }

  /** After the answer, also the one of a form that closed by itself. */
  report(change: BulkChange, answer: BulkAnswer): void {
    const doneIds = answer.items.filter((item) => item.state === 'done').map((item) => item.id);
    const isPartly = doneIds.length < answer.items.length;

    if (change.action.kind === 'archive') {
      doneIds.forEach((id) => this.deviceCopy.drop(id));
    }

    change.changed?.(doneIds);
    this.changes.changed();

    const firstName = answer.items.find((item) => item.state === 'done')?.name ?? null;
    const text = doneText(change.action, answer.changed, firstName);
    const eventId = answer.event_id;

    if (text) {
      this.toasts.success(text, {
        action: eventId ? { label: 'Undo', run: () => this.changes.undo(eventId) } : undefined,
      });
    }

    if (isPartly) {
      this.showPartly(change, answer);
    }
  }

  private showPartly(change: BulkChange, answer: BulkAnswer): void {
    this.surfaces.open<PartlyDoneDialog, PartlyDoneData>(PartlyDoneDialog, {
      kind: 'dialog',
      title: partlyTitle(change.action, doneCount(answer), answer.items.length),
      data: {
        action: change.action,
        items: answer.items,
        retry: (modelIds) => this.run({ ...change, modelIds }),
      },
    });
  }
}

function doneCount(answer: BulkAnswer): number {
  return answer.items.filter((item) => item.state === 'done').length;
}
