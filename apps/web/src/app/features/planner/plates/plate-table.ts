/** "Plates in order" (boards K55, K56 and K61): a table, and cards on a phone. Saves nothing. */
import { Component, computed, inject, input, output } from '@angular/core';

import { Viewport } from '../../../core/shell/viewport';
import { Status } from '../../../shared/ui/feedback';
import { Icon } from '../../../shared/ui/icon/icon';
import type { PlanRow } from '../data/plan-types';
import { rowStatusView } from '../text/row-status';
import {
  ACTION_WORDS,
  durationText,
  plateName,
  rowAction,
  rowTags,
  reserveLines,
  spoolName,
  timeCell,
  type PlateRow,
  type RowAction,
} from './plate-row';
import { injectSourceNow } from './source-now';

export interface PlateMenuAsked {
  row: PlanRow;
  origin: HTMLElement;
  /** Set by the row's own button; without it the menu of the row is asked for. */
  action?: RowAction;
  isProposal?: boolean;
  /** The rows of the proposal on screen: the accepted plan has others, or none. */
  rows?: readonly PlanRow[];
}

@Component({
  selector: 'app-plate-table',
  imports: [Icon, Status],
  host: { class: 'block' },
  templateUrl: './plate-table.html',
})
export class PlateTable {
  readonly rows = input.required<readonly PlanRow[]>();

  readonly hasDemoMark = input(false);

  /** A proposal's table has no marking actions. */
  readonly isProposal = input(false);

  /** Run ids that are ticked; null while nothing is being chosen. */
  readonly ticked = input<ReadonlySet<string> | null>(null);

  readonly tickAsked = output<string>();

  readonly menuAsked = output<PlateMenuAsked>();

  protected readonly viewport = inject(Viewport);

  private readonly sourceNow = injectSourceNow();

  protected readonly view = computed(() => {
    const now = this.sourceNow();

    return (this.rows() as readonly PlateRow[]).map((row) => {
      const server = row.server;
      const missingSlot = server?.has_started ? 'Unknown' : 'None';
      const name = server
        ? plateName(server.plate)
        : [row.plateNumber, row.plateName ?? 'Unknown plate'].filter(Boolean).join(' ');

      return {
        row,
        name,
        under: server
          ? [server.plate.project_name, server.plate.part_names.join(', ')]
              .filter(Boolean)
              .join(' · ')
          : '',
        tags: rowTags(row, !this.hasDemoMark()),
        spools:
          server && server.lines.length > 0
            ? server.lines.map((line) => (line.spool ? spoolName(line.spool) : 'None'))
            : [row.spoolName ?? 'None'],
        slots:
          server && server.lines.length > 0
            ? server.lines.map((line) => line.slot ?? missingSlot)
            : [row.slot ?? missingSlot],
        reserve: reserveLines(row),
        duration: durationText(row),
        start: timeCell(row, 'start', now),
        end: timeCell(row, 'end', now),
        status: rowStatusView(row.status),
        action: rowAction(row),
      };
    });
  });

  protected readonly actionWords = ACTION_WORDS;

  protected ask(row: PlanRow, event: Event, action?: RowAction): void {
    this.menuAsked.emit({
      row,
      origin: event.currentTarget as HTMLElement,
      action,
      isProposal: this.isProposal(),
      rows: this.isProposal() ? this.rows() : undefined,
    });
  }
}
