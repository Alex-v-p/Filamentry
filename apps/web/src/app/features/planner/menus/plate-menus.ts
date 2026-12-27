/**
 * Opens the menu of a plate row and does what is chosen there. A table of plates is wired with
 * `(menuAsked)="plateMenus.open($event)"`.
 */
import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { ApiClient } from '../../../core/api/api-client';
import { Viewport } from '../../../core/shell/viewport';
import { PrintResultForms } from '../../../shared/prints/result-form/print-result-forms';
import { Surfaces, openMenu } from '../../../shared/ui/surface';
import { Toasts } from '../../../shared/ui/toast';
import { filamentLinks } from '../../filament/data/filament-links';
import { ProjectChanges } from '../data/project-changes';
import { MarkStartedDialog, type MarkStartedData } from '../marks/mark-started-dialog';
import { ConfirmDialog, type ConfirmQuestion } from '../messages/confirm-dialog';
import { DraftChanges } from '../messages/draft-changes';
import type { PlateMenuAsked } from '../plates/plate-table';
import { plateName, rowAction, type PlateRow, type ServerRow } from '../plates/plate-row';
import { PinDialog, type PinData } from '../sheets/pin-dialog';
import {
  SpoolChoiceDialog,
  type ChosenSpool,
  type SpoolChoiceData,
} from '../sheets/spool-choice-dialog';
import { plateMenu, type PlateDoes } from './plate-menu';

const ALL_ROWS = 200;

/** The plates that wait for this one, so that the question names every one that goes along. */
export function waitersOf(rows: readonly ServerRow[], runId: string): ServerRow[] {
  return rows.filter(
    (row) => row.waits_for_fit_of?.run_id === runId || row.left_out?.waits_for?.run_id === runId,
  );
}

@Injectable({ providedIn: 'root' })
export class PlateMenus {
  private readonly api = inject(ApiClient);

  private readonly surfaces = inject(Surfaces);

  private readonly toasts = inject(Toasts);

  private readonly router = inject(Router);

  private readonly viewport = inject(Viewport);

  private readonly forms = inject(PrintResultForms);

  private readonly draft = inject(DraftChanges);

  private readonly changes = inject(ProjectChanges);

  open({ row, origin, action, isProposal }: PlateMenuAsked): void {
    const server = (row as PlateRow).server;

    if (!server) {
      return;
    }

    const does = this.doesFrom(origin);

    if (action) {
      does.rowButton(server);
      return;
    }

    const name = plateName(server.plate);

    openMenu(this.surfaces, {
      title: `Options for ${name}`,
      heading: name,
      origin,
      entries: plateMenu(row, does, { isProposal, onPhone: this.viewport.isPhone() }),
    });
  }

  /** "Choose spool" for one plate or for the ticked ones (board K27.24). */
  async chooseSpool(runIds: string[], origin: HTMLElement): Promise<void> {
    const chosen = await this.surfaces.open<SpoolChoiceDialog, SpoolChoiceData, ChosenSpool[]>(
      SpoolChoiceDialog,
      { kind: 'dialog', title: 'Choose another spool', origin, data: { runIds } },
    ).closed;

    if (!chosen) {
      return;
    }

    const changes = (spoolOf: (one: ChosenSpool) => string | null) =>
      runIds.flatMap((runId) =>
        chosen.map((one) => ({
          kind: 'spool' as const,
          run_id: runId,
          channel: one.channel,
          spool_id: spoolOf(one),
        })),
      );

    await this.draft.save({
      doing: 'choosing the spool',
      notDone: 'The spool isn’t chosen.',
      changes: changes((one) => one.spoolId),
      text: 'Spool chosen',
      calculate: 'plates_changed',
    });
  }

  /** Leaves plates out of the plan; asks first when others wait for one of them (K27.5). */
  async leaveOut(rows: ServerRow[], origin: HTMLElement): Promise<void> {
    const ids = new Set(rows.map((row) => row.plate.run_id));
    let waiting: ServerRow[] = [];

    try {
      const page = await firstValueFrom(
        this.api.get('/api/v1/planner/plates', { query: { limit: ALL_ROWS } }),
      );

      waiting = rows
        .flatMap((row) => waitersOf(page.items, row.plate.run_id))
        .filter((row) => !ids.has(row.plate.run_id));
    } catch {
      this.toasts.error('Nothing was left out. The plates didn’t load.');
      return;
    }

    if (waiting.length > 0) {
      const names = [...new Set(waiting.map((row) => plateName(row.plate)))];
      const goAlong = names.length === 1 ? 'waits' : 'wait';
      const ok = await this.ask(origin, `Leave out ${plateName(rows[0].plate)}?`, {
        sentences: [`${names.join(', ')} ${goAlong} for it and will be left out too.`],
        confirm: 'See the plan without them',
      });

      if (!ok) {
        return;
      }
    }

    const change = (isLeftOut: boolean) =>
      [...ids].map((runId) => ({
        kind: 'left_out' as const,
        run_id: runId,
        is_left_out: isLeftOut,
      }));
    const what = rows.length === 1 ? plateName(rows[0].plate) : `${rows.length} plates`;

    await this.draft.save({
      doing: `leaving out ${what}`,
      notDone: `${what} isn’t left out.`,
      changes: change(true),
      text: `${what} left out of the next plan`,
      undo: change(false),
      calculate: 'left_out',
    });
  }

  private ask(origin: HTMLElement, title: string, data: ConfirmQuestion): Promise<boolean> {
    return this.surfaces
      .open<ConfirmDialog, ConfirmQuestion, boolean>(ConfirmDialog, {
        kind: 'dialog',
        title,
        origin,
        data,
      })
      .closed.then((ok) => ok === true);
  }

  private doesFrom(origin: HTMLElement): PlateDoes {
    const refresh = () => this.changes.changed();

    return {
      rowButton: (row) => this.rowButton(row, origin),
      pin: (row) => void this.pin(row, origin),
      unpin: (row) => void this.savePin(row, null),
      chooseSpool: (row) => void this.chooseSpool([row.plate.run_id], origin),
      leaveOut: (row) => void this.leaveOut([row], origin),
      addToPlan: (row) => void this.addToPlan(row),
      printAgain: (row) => void this.printAgain(row, origin),
      markStarted: (row) => {
        this.surfaces.open<MarkStartedDialog, MarkStartedData>(MarkStartedDialog, {
          kind: 'dialog',
          title: 'Mark as started',
          origin,
          data: { runId: row.plate.run_id },
        });
      },
      markPrinted: (row) =>
        void this.forms
          .open(
            row.attempt_id
              ? { use: 'confirm', printId: row.attempt_id }
              : {
                  use: 'log',
                  about: { plannedRunId: row.plate.run_id, plateId: row.plate.plate_id },
                },
            origin,
          )
          .then(refresh),
      confirm: (row) => {
        if (row.attempt_id) {
          void this.forms.open({ use: 'confirm', printId: row.attempt_id }, origin).then(refresh);
        }
      },
    };
  }

  private rowButton(row: ServerRow, origin: HTMLElement): void {
    switch (rowAction({ server: row } as PlateRow)) {
      case 'confirm':
        this.doesFrom(origin).confirm(row);
        break;

      case 'fix':
        void this.chooseSpool([row.plate.run_id], origin);
        break;

      case 'weigh': {
        const spool = row.left_out?.spool ?? row.lines[0]?.spool;
        const link = filamentLinks.weigh(spool?.spool_id);

        void this.router.navigate([link.path], { queryParams: link.query });
        break;
      }

      case 'add_file':
        void this.router.navigateByUrl('/add');
        break;
    }
  }

  private async pin(row: ServerRow, origin: HTMLElement): Promise<void> {
    const answer = await this.surfaces.open<PinDialog, PinData, { place: number | null }>(
      PinDialog,
      { kind: 'dialog', title: 'Pin to a place', origin, data: { row } },
    ).closed;

    if (answer) {
      await this.savePin(row, answer.place);
    }
  }

  private async savePin(row: ServerRow, place: number | null): Promise<void> {
    const name = plateName(row.plate);
    const change = (to: number | null) => [
      { kind: 'pin' as const, run_id: row.plate.run_id, place: to },
    ];

    await this.draft.save({
      doing: place === null ? `removing the pin of ${name}` : `pinning ${name}`,
      notDone: place === null ? 'The pin isn’t removed.' : `${name} isn’t pinned.`,
      changes: change(place),
      text: place === null ? 'Pin removed' : `${name} pinned to place ${place}`,
      undo: change(row.is_pinned ? row.place : null),
      calculate: place === null ? undefined : 'pinned',
    });
  }

  private async addToPlan(row: ServerRow): Promise<void> {
    // A plate the planner left out is tried again by every calculation: nothing to store.
    if (row.status !== 'left_out_by_you') {
      this.draft.calculate('plates_changed');
      return;
    }

    const change = (isLeftOut: boolean) => [
      { kind: 'left_out' as const, run_id: row.plate.run_id, is_left_out: isLeftOut },
    ];
    const name = plateName(row.plate);

    await this.draft.save({
      doing: `putting back ${name}`,
      notDone: `${name} isn’t added.`,
      changes: change(false),
      text: `${name} added to the next plan`,
      undo: change(true),
      calculate: 'plates_changed',
    });
  }

  private async printAgain(row: ServerRow, origin: HTMLElement): Promise<void> {
    const { project_id: projectId, plate_id: plateId } = row.plate;
    const name = plateName(row.plate);

    if (!projectId) {
      this.toasts.error(`${name} belongs to no project. Add its model to the plan again.`);
      return;
    }

    const ok = await this.ask(origin, `Print ${name} again?`, {
      sentences: ['It gets a new place in the next plan. Nothing changes until you accept it.'],
      confirm: 'See the new plan',
    });

    if (!ok) {
      return;
    }

    const change = (times: number) => [
      { kind: 'print_again' as const, project_id: projectId, plate_id: plateId, times },
    ];

    await this.draft.save({
      doing: `adding ${name} again`,
      notDone: `${name} isn’t added again.`,
      changes: change(1),
      text: `${name} will be printed again`,
      undo: change(0),
      calculate: 'print_again',
    });
  }
}
