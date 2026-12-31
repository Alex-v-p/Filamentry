/** What the buttons of the planner page change. Nothing here reaches a printer. */
import { Injectable, inject } from '@angular/core';

import { ApiClient } from '../../../core/api/api-client';
import { SaveActions, type SaveAction } from '../../../core/saves/save-actions';
import { Surfaces } from '../../../shared/ui/surface';
import type { PlateView } from '../data/page-types';
import { ProjectChanges } from '../data/project-changes';
import { LinkPrintDialog, type LinkPrintData } from '../marks/link-print-dialog';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { PrintEndsDialog, type PrintEndsData } from '../marks/print-ends-dialog';
import { CheckFiguresDialog, type CheckFiguresData } from '../figures/check-figures-dialog';

interface Undoable {
  event_id: string | null;
}

@Injectable({ providedIn: 'root' })
export class PlanActions {
  private readonly api = inject(ApiClient);

  private readonly changes = inject(ProjectChanges);

  private readonly saves = inject(SaveActions);

  private readonly forms = inject(PrintResultForms);

  private readonly surfaces = inject(Surfaces);

  acceptChange(offer: string): void {
    this.change('accepting the change', 'The change isn’t accepted.', 'New plan accepted', (key) =>
      this.api.post('/api/v1/planner/plan/accept-change', {
        body: { offer },
        idempotencyKey: key,
      }),
    );
  }

  keepPlan(spoolId: string, weighedAt: string | null): void {
    this.change('keeping your plan', 'Your plan isn’t kept.', 'Your plan stays as it was', (key) =>
      this.api.post('/api/v1/planner/spools/{spool_id}/keep-plan', {
        path: { spool_id: spoolId },
        body: { weighed_at: weighedAt },
        idempotencyKey: key,
      }),
    );
  }

  leaveOutside(attemptId: string): void {
    this.change(
      'leaving the print out',
      'The print isn’t left out.',
      'The print stays outside the plan',
      (key) =>
        this.api.post('/api/v1/planner/prints/{attempt_id}/outside', {
          path: { attempt_id: attemptId },
          idempotencyKey: key,
        }),
    );
  }

  keepOut(runId: string): void {
    this.change('keeping it left out', 'Nothing is saved.', 'It stays left out', (key) =>
      this.api.post('/api/v1/planner/runs/{run_id}/keep-out', {
        path: { run_id: runId },
        idempotencyKey: key,
      }),
    );
  }

  /** Into the draft; the caller then calculates. */
  addToPlan(runId: string, then: () => void): void {
    void this.saves.run({
      doing: 'adding the plate to the plan',
      notDone: 'The plate isn’t added.',
      send: (key) =>
        this.api.patch('/api/v1/planner/draft', {
          body: { changes: [{ kind: 'left_out', run_id: runId, is_left_out: false }] },
          idempotencyKey: key,
        }),
      done: () => {
        this.changes.changed();
        then();
      },
    });
  }

  discardDraft(): void {
    this.change(
      'discarding the changes',
      'The changes aren’t discarded.',
      'Changes discarded',
      (key) => this.api.post('/api/v1/planner/draft/discard', { idempotencyKey: key }),
    );
  }

  answerMissed(runId: string, plannedAt: string, answer: 'not_started' | 'seen'): void {
    void this.saves.run({
      doing: 'saving your answer',
      notDone: 'Your answer isn’t saved.',
      send: (key) =>
        this.api.post('/api/v1/planner/visits/{run_id}/missed', {
          path: { run_id: runId },
          body: { planned_at: plannedAt, answer },
          idempotencyKey: key,
        }),
      done: () => this.changes.changed(),
    });
  }

  enterEnd(attemptId: string): void {
    this.surfaces.open<PrintEndsDialog, PrintEndsData>(PrintEndsDialog, {
      kind: 'dialog',
      title: 'When does this print end?',
      data: { attemptId },
    });
  }

  linkPrint(attemptId: string): void {
    this.surfaces.open<LinkPrintDialog, LinkPrintData>(LinkPrintDialog, {
      kind: 'dialog',
      title: 'Which plate is printing?',
      data: { attemptId },
    });
  }

  /** Writes down a print that the owner started. */
  markStarted(runId: string): void {
    const origin =
      document.activeElement instanceof HTMLElement ? document.activeElement : document.body;
    void this.forms
      .commit({ use: 'log', about: { plannedRunId: runId } }, 'started', origin)
      .then(() => this.changes.changed());
  }

  checkFigures(plates: readonly PlateView[]): void {
    this.surfaces.open<CheckFiguresDialog, CheckFiguresData>(CheckFiguresDialog, {
      kind: 'dialog',
      title: 'Check the estimate',
      data: { plates, next: (left) => this.checkFigures(left) },
    });
  }

  /** Saves, says so and offers Undo when the server can. */
  private change(
    doing: string,
    notDone: string,
    said: string,
    send: SaveAction<unknown>['send'],
  ): void {
    void this.saves.run({
      doing,
      notDone,
      send,
      done: (result) => {
        this.changes.changed();

        const eventId = (result as Undoable | null)?.event_id;

        return { text: said, undo: eventId ? this.undo(eventId) : undefined };
      },
      refused: () => this.changes.changed(),
    });
  }

  private undo(eventId: string): SaveAction<unknown> {
    return {
      doing: 'undoing the change',
      notDone: 'Couldn’t undo this.',
      send: (key) =>
        this.api.post('/api/v1/planner/undo/{event_id}', {
          path: { event_id: eventId },
          idempotencyKey: key,
        }),
      done: () => this.changes.changed(),
    };
  }
}
