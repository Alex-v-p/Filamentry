/**
 * Choices of the owner go into the draft on the server at once (D5, "There is one draft"), with a
 * message and Undo. Some then ask for a new plan; nothing changes until that one is accepted.
 */
import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import type { components } from '../../../core/api/generated/api';
import { SaveActions, type ActionOutcome } from '../../../core/saves/save-actions';
import { AskedCalculations } from '../data/asked-calculations';
import { plannerLinks } from '../data/planner-links';
import { ProjectChanges } from '../data/project-changes';

export type DraftChange = components['schemas']['DraftUpdate']['changes'][number];

export type CauseCode = components['schemas']['CauseCode'];

export interface DraftSave {
  /** "putting Frame back" */
  doing: string;
  notDone: string;
  changes: DraftChange[];
  /** The message once it is saved. */
  text: string;
  /** What takes it back. Without it there is no Undo. */
  undo?: DraftChange[];
  /** Ask for a new plan with this cause, and open the planner where it shows. */
  calculate?: CauseCode;
}

@Injectable({ providedIn: 'root' })
export class DraftChanges {
  private readonly api = inject(ApiClient);

  private readonly saves = inject(SaveActions);

  private readonly changes = inject(ProjectChanges);

  private readonly router = inject(Router);

  private readonly asked = inject(AskedCalculations);

  save(change: DraftSave): Promise<ActionOutcome> {
    return this.saves.run({
      doing: change.doing,
      notDone: change.notDone,
      send: (idempotencyKey) => this.send(change.changes, idempotencyKey),
      done: () => {
        this.changes.changed();

        if (change.calculate) {
          this.calculate(change.calculate);
        }

        const undo = change.undo;

        return {
          text: change.text,
          undo: undo && {
            doing: `undoing: ${change.doing}`,
            notDone: 'Couldn’t undo this.',
            send: (idempotencyKey: string) => this.send(undo, idempotencyKey),
            done: () => this.changes.changed(),
          },
        };
      },
    });
  }

  /** Looks for a new plan and shows the planner, where it is followed. */
  calculate(cause: CauseCode): void {
    void this.saves.run({
      doing: 'looking for a new plan',
      notDone: 'No new plan is being looked for.',
      send: (idempotencyKey) =>
        this.api.post('/api/v1/planner/calculations', { body: { cause }, idempotencyKey }),
      done: (calculation) => {
        if (calculation) {
          this.asked.ask(calculation.calculation_id);
        }

        this.changes.changed();
        void this.router.navigateByUrl(plannerLinks.plan);
      },
    });
  }

  private send(changes: DraftChange[], idempotencyKey: string) {
    return this.api.patch('/api/v1/planner/draft', { body: { changes }, idempotencyKey });
  }
}
