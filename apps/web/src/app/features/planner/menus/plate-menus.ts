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
import { addFileFor } from '../data/planner-links';
import { CheckFiguresDialog, type CheckFiguresData } from '../figures/check-figures-dialog';
import { EnterFiguresDialog, type EnterFiguresData } from '../figures/enter-figures-dialog';
import { OtherFilamentDialog, type OtherFilamentData } from '../figures/other-filament-dialog';
import { isSameFilament, type FigureLine } from '../figures/plate-figures';
import { MarkStartedDialog, type MarkStartedData } from '../marks/mark-started-dialog';
import { ConfirmDialog, type ConfirmQuestion } from '../messages/confirm-dialog';
import { DraftChanges } from '../messages/draft-changes';
import type { PlateMenuAsked } from '../plates/plate-table';
import { plateName, rowAction, type PlateRow, type ServerRow } from '../plates/plate-row';
import { PinDialog, type PinData } from '../sheets/pin-dialog';
import {
  SpoolChoiceDialog,
  spoolChanges,
  type ChosenSpool,
  type SpoolChoiceData,
} from '../sheets/spool-choice-dialog';
import { NO_WISHES, againKey, draftWishes, pinOf, type DraftWishes } from './draft-wishes';
import { plateMenu, type PlateDoes } from './plate-menu';

const ALL_ROWS = 200;

/** What a chosen menu entry goes by, besides its row. */
interface Context {
  wishes: DraftWishes;
  /** The rows of a proposal; without them the accepted plan is read. */
  planRows?: ServerRow[];
}

function isSameLine(one: FigureLine, other: FigureLine): boolean {
  return one.channel === other.channel && isSameFilament(one, other);
}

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

  async open({ row, origin, action, isProposal, rows }: PlateMenuAsked): Promise<void> {
    const server = (row as PlateRow).server;

    if (!server) {
      return;
    }

    const planRows = isProposal
      ? (rows as readonly PlateRow[] | undefined)?.flatMap((one) => one.server ?? [])
      : undefined;

    if (action) {
      this.doesFrom(origin, { wishes: NO_WISHES, planRows }).rowButton(server);
      return;
    }

    const wishes = await this.readWishes();

    if (!wishes) {
      return;
    }

    const name = plateName(server.plate);

    openMenu(this.surfaces, {
      title: `Options for ${name}`,
      heading: name,
      origin,
      entries: plateMenu(row, this.doesFrom(origin, { wishes, planRows }), {
        isProposal,
        onPhone: this.viewport.isPhone(),
        wishes,
      }),
    });
  }

  private async readWishes(): Promise<DraftWishes | null> {
    try {
      return draftWishes(await firstValueFrom(this.api.get('/api/v1/planner/draft')));
    } catch {
      this.toasts.error('Nothing was changed. The plates didn’t load.');
      return null;
    }
  }

  /** "Choose spool" for one plate or for the ticked ones (board K27.24). */
  async chooseSpool(rows: ServerRow[], origin: HTMLElement): Promise<void> {
    const data: SpoolChoiceData = { runIds: rows.map((row) => row.plate.run_id) };

    if (rows.length > 1) {
      try {
        data.channels = await this.channelsOf(rows);
      } catch {
        this.toasts.error('Nothing was changed. The spools didn’t load.');
        return;
      }
    }

    await this.choose(data, origin);
  }

  chooseRun(runId: string, origin: HTMLElement): Promise<void> {
    return this.choose({ runIds: [runId] }, origin);
  }

  private async choose(data: SpoolChoiceData, origin: HTMLElement): Promise<void> {
    const chosen = await this.surfaces.open<SpoolChoiceDialog, SpoolChoiceData, ChosenSpool[]>(
      SpoolChoiceDialog,
      { kind: 'dialog', title: 'Choose another spool', origin, data },
    ).closed;

    if (!chosen) {
      return;
    }

    const agreed = await this.agreeOn(chosen, origin);

    if (agreed === 'away') {
      return;
    }

    // "Keep black" goes back to the list of spools.
    if (!agreed) {
      await this.choose(data, origin);
      return;
    }

    const direct = data.runIds.length === 1 && agreed.every((line) => !line.other);
    await this.draft.save({
      doing: 'choosing the spool',
      notDone: 'The spool isn’t chosen.',
      changes: spoolChanges(data, agreed),
      text: 'Spool chosen',
      calculate: direct ? undefined : 'plates_changed',
      undo: direct
        ? agreed.map((line) => ({
            kind: 'spool',
            run_id: data.runIds[0],
            channel: line.channel,
            spool_id: line.before,
          }))
        : undefined,
    });
  }

  /**
   * Asks for the owner's OK, and figures, for every chosen spool with another filament than the
   * plate is planned with (K27.27 to K27.29). Null when it wasn't given for one of them.
   */
  private async agreeOn(
    chosen: readonly ChosenSpool[],
    origin: HTMLElement,
  ): Promise<ChosenSpool[] | 'away' | null> {
    const others = chosen.filter((one) => one.other);

    if (others.length === 0) {
      return [...chosen];
    }

    // The figures hold every colour of the plate, so they are asked for once, with all of them.
    const lines = others[0].other!.lines.map(
      (line) =>
        others
          .find((one) => one.channel === line.channel)
          ?.other!.lines.find((one) => one.channel === line.channel) ?? line,
    );
    const plate = others[0].other!.plate;
    const own = await this.ownFilaments(plate.plate_id);

    if (own && lines.every((line) => own.some((one) => isSameLine(one, line)))) {
      return chosen.map((one) => (one.other ? { ...one, approval: null } : one));
    }

    let estimateId: string | null = null;

    const end = await this.surfaces.open<OtherFilamentDialog, OtherFilamentData, 'away'>(
      OtherFilamentDialog,
      {
        kind: 'dialog',
        title: others.some((one) => one.other!.isOtherMaterial)
          ? 'Print it in another material?'
          : 'Print it in another colour?',
        origin,
        data: {
          plate,
          lines,
          channel: others[0].channel,
          before: others[0].other!.before,
          isOtherMaterial: others.some((one) => one.other!.isOtherMaterial),
          agreed: (found) => (estimateId = found),
        },
      },
    ).closed;

    if (estimateId === null) {
      return end ?? null;
    }

    const found: string = estimateId;

    return chosen.map((one) => {
      const line = one.other?.lines.find((other) => other.channel === one.channel);

      return line
        ? {
            ...one,
            approval: {
              material: line.material ?? null,
              colourName: line.colour_name ?? null,
              estimateId: found,
            },
          }
        : one;
    });
  }

  /** What the plate was sliced for; null when that isn't known, so that the OK is asked for. */
  private async ownFilaments(plateId: string): Promise<FigureLine[] | null> {
    try {
      const plate = await firstValueFrom(
        this.api.get('/api/v1/imports/plates/{plate_id}', { path: { plate_id: plateId } }),
      );

      return plate.channels;
    } catch {
      return null;
    }
  }

  /** The colour number of each plate of a choice for several; each plate has one colour. */
  private async channelsOf(rows: ServerRow[]): Promise<Map<string, number>> {
    const found = await Promise.all(
      rows.map(async (row): Promise<[string, number] | null> => {
        const runId = row.plate.run_id;
        let channel = row.lines[0]?.channel;

        // A left-out row can be without lines: then the server says which colour it has.
        if (channel === undefined) {
          const view = await firstValueFrom(
            this.api.get('/api/v1/planner/plates/{run_id}/spools', { path: { run_id: runId } }),
          );

          channel = view.groups[0]?.channel;
        }

        return channel === undefined ? null : [runId, channel];
      }),
    );

    return new Map(found.filter((one) => one !== null));
  }

  /** Leaves plates out of the plan; asks first when others wait for one of them (K27.5). */
  async leaveOut(rows: ServerRow[], origin: HTMLElement, context?: Context): Promise<void> {
    const ids = new Set(rows.map((row) => row.plate.run_id));
    const wishes = context?.wishes ?? (await this.readWishes());

    if (!wishes) {
      return;
    }

    let planRows = context?.planRows;

    if (!planRows) {
      try {
        const page = await firstValueFrom(
          this.api.get('/api/v1/planner/plates', { query: { limit: ALL_ROWS } }),
        );

        planRows = page.items;
      } catch {
        this.toasts.error('Nothing was left out. The plates didn’t load.');
        return;
      }
    }

    const waiting = rows
      .flatMap((row) => waitersOf(planRows, row.plate.run_id))
      .filter((row) => !ids.has(row.plate.run_id));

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

    const change = (isLeftOut: (row: ServerRow) => boolean) =>
      rows.map((row) => ({
        kind: 'left_out' as const,
        run_id: row.plate.run_id,
        is_left_out: isLeftOut(row),
      }));
    const what = rows.length === 1 ? plateName(rows[0].plate) : `${rows.length} plates`;

    await this.draft.save({
      doing: `leaving out ${what}`,
      notDone: `${what} isn’t left out.`,
      changes: change(() => true),
      text: `${what} left out of the next plan`,
      undo: change(
        (row) => wishes.leftOut.get(row.plate.run_id) ?? row.status === 'left_out_by_you',
      ),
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

  private doesFrom(origin: HTMLElement, context: Context): PlateDoes {
    const refresh = () => this.changes.changed();

    return {
      rowButton: (row) => this.rowButton(row, origin, context),
      pin: (row) => void this.pin(row, origin, context),
      unpin: (row) => void this.savePin(row, null, context.wishes),
      addFile: (row) => {
        const link = addFileFor(row.plate);

        void this.router.navigate([link.path], { queryParams: link.query });
      },
      chooseSpool: (row) => void this.chooseSpool([row], origin),
      leaveOut: (row) => void this.leaveOut([row], origin, context),
      addToPlan: (row) => void this.addToPlan(row, context.wishes),
      printAgain: (row) => void this.printAgain(row, origin, context.wishes),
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
                  about: {
                    plannedRunId: row.plate.run_id,
                    plateId: row.plate.plate_id,
                    name: row.plate.name ?? undefined,
                  },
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

  private rowButton(row: ServerRow, origin: HTMLElement, context: Context): void {
    switch (rowAction({ server: row } as PlateRow)) {
      case 'confirm':
        this.doesFrom(origin, context).confirm(row);
        break;

      case 'fix':
        void this.chooseSpool([row], origin);
        break;

      case 'weigh': {
        const spool = row.left_out?.spool ?? row.lines[0]?.spool;
        const link = filamentLinks.weigh(spool?.spool_id);

        void this.router.navigate([link.path], { queryParams: link.query });
        break;
      }

      case 'add_file':
        this.doesFrom(origin, context).addFile(row);
        break;

      case 'enter':
        this.enterFigures(row, origin);
        break;

      case 'check':
        this.surfaces.open<CheckFiguresDialog, CheckFiguresData>(CheckFiguresDialog, {
          kind: 'dialog',
          title: 'Check the estimate',
          origin,
          data: { plates: [row.plate] },
        });
        break;
    }
  }

  private enterFigures(row: ServerRow, origin: HTMLElement): void {
    this.surfaces.open<EnterFiguresDialog, EnterFiguresData>(EnterFiguresDialog, {
      kind: 'dialog',
      title: 'Enter an estimate',
      origin,
      data: { plateId: row.plate.plate_id, name: plateName(row.plate) },
    });
  }

  private async pin(row: ServerRow, origin: HTMLElement, context: Context): Promise<void> {
    const { wishes, planRows: rows } = context;
    const answer = await this.surfaces.open<PinDialog, PinData, { place: number | null }>(
      PinDialog,
      { kind: 'dialog', title: 'Pin to a place', origin, data: { row, wishes, rows } },
    ).closed;

    if (answer) {
      await this.savePin(row, answer.place, wishes);
    }
  }

  private async savePin(row: ServerRow, place: number | null, wishes: DraftWishes): Promise<void> {
    const name = plateName(row.plate);
    const change = (to: number | null) => [
      { kind: 'pin' as const, run_id: row.plate.run_id, place: to },
    ];

    await this.draft.save({
      doing: place === null ? `removing the pin of ${name}` : `pinning ${name}`,
      notDone: place === null ? 'The pin isn’t removed.' : `${name} isn’t pinned.`,
      changes: change(place),
      text: place === null ? 'Pin removed' : `${name} pinned to place ${place}`,
      undo: change(pinOf(row, wishes)),
      calculate: place === null ? undefined : 'pinned',
    });
  }

  private async addToPlan(row: ServerRow, wishes: DraftWishes): Promise<void> {
    const wished = wishes.leftOut.get(row.plate.run_id);
    const isLeftOutByOwner = wished ?? row.status === 'left_out_by_you';

    // A plate the planner left out is tried again by every calculation: nothing to store.
    if (!isLeftOutByOwner) {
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

  private async printAgain(
    row: ServerRow,
    origin: HTMLElement,
    wishes: DraftWishes,
  ): Promise<void> {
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
    const before = wishes.again.get(againKey(projectId, plateId)) ?? 0;

    await this.draft.save({
      doing: `adding ${name} again`,
      notDone: `${name} isn’t added again.`,
      changes: change(before + 1),
      text: `${name} will be printed again`,
      undo: change(before),
      calculate: 'print_again',
    });
  }
}
