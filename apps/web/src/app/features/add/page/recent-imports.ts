import { Component, computed, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Status } from '../../../shared/ui/feedback';
import { formatFileSize } from '../../../shared/adding/file-size';
import { pastMoment } from '../../library/tiles/tile-dates';
import { importLinks } from '../data/import-links';
import type { ImportRow } from '../data/import-types';
import { foundWords, isBeingRead, rowAction, statusWords } from '../text/status-words';

const SHOWN = 4;

/** The newest being checked, the 2 newest that need you, the newest added one (B1). */
export function pickRecent(items: readonly ImportRow[]): ImportRow[] {
  const checking = items.filter((row) => isBeingRead(row.status)).slice(0, 1);
  const needsYou = items
    .filter((row) => ['ready', 'question', 'not_read'].includes(row.status))
    .slice(0, 2);
  const added = items.filter((row) => row.status === 'added').slice(0, 1);
  const chosen = new Set([...checking, ...needsYou, ...added]);

  for (const row of items) {
    if (chosen.size >= SHOWN) {
      break;
    }

    chosen.add(row);
  }

  // The server's order: newest first.
  return items.filter((row) => chosen.has(row));
}

@Component({
  selector: 'app-recent-imports',
  imports: [RouterLink, Status],
  host: { class: 'col g12' },
  template: `
    <div class="row sp">
      <h2 class="t2">Recent imports</h2>

      @if (allLink) {
        <a class="link" [routerLink]="allLink">See all {{ total() }}</a>
      }
    </div>

    <ul class="panel col">
      @for (row of rows(); track row.row.id) {
        <li class="row wrap g12 border-line px-5 py-3 not-first:border-t">
          <span class="min-w-48 grow [overflow-wrap:anywhere]">
            <b class="block">{{ row.row.file_name }}</b>

            <span class="s m block">{{ row.facts }}</span>
          </span>

          <app-status [kind]="row.status.kind" [icon]="row.status.icon" [words]="row.status.word" />

          <span class="s min-w-40 grow">{{ row.found }}</span>

          <span class="s m nw">{{ row.when }}</span>

          @if (row.action === 'Open') {
            <a class="btn sm quiet" [routerLink]="modelLink(row.row.model_id!)">Open</a>
          } @else if (row.action) {
            <a class="btn sm" [routerLink]="reviewLink(row.row.id)">{{ row.action }}</a>
          } @else if (row.isBeingRead) {
            <button type="button" class="btn sm quiet" (click)="cancel.emit(row.row)">
              Cancel
            </button>
          }
        </li>
      }
    </ul>
  `,
})
export class RecentImports {
  readonly items = input.required<readonly ImportRow[]>();

  readonly total = input.required<number>();

  readonly cancel = output<ImportRow>();

  protected readonly allLink = importLinks.allImports;

  protected readonly modelLink = importLinks.model;

  protected readonly reviewLink = importLinks.review;

  protected readonly rows = computed(() =>
    pickRecent(this.items()).map((row) => ({
      row,
      facts: [
        row.size_bytes === null ? null : formatFileSize(row.size_bytes),
        row.device ? `from a ${row.device}` : null,
        row.goes_with.length > 0
          ? `and ${row.goes_with.map((one) => one.file_name).join(', ')}`
          : null,
      ]
        .filter(Boolean)
        .join(', '),
      status: statusWords(row.status),
      isBeingRead: isBeingRead(row.status),
      found: foundWords(row),
      when: pastMoment(row.created_at, Date.now()) ?? '',
      action: rowAction(row),
    })),
  );
}
