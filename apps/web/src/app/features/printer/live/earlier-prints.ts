/** The last five prints that are done; three on a phone. Which ones is the server's choice. */
import { Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiClient } from '../../../core/api/api-client';
import { keepFresh } from '../../../core/data/freshness';
import { createResource } from '../../../core/data/resource';
import { formatDate } from '../../../core/format/instant';
import { Status, StatusKind } from '../../../shared/ui/feedback/status';
import type { IconName } from '../../../shared/ui/icon/icons';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { formatGramsAmount } from '../../../shared/ui/numbers/amounts';
import { printerLinks } from '../printer-links';
import type { PrintData, PrintRowData } from './page-types';
import { printName } from './words';

/** Enough to find the rows of the five, also with many prints that still wait. */
const ROWS_ASKED = 100;

const PHONE_ROWS = 3;

interface Result {
  kind: StatusKind;

  icon: IconName;

  words: string;
}

interface Row {
  id: string;

  date: string;

  name: string;

  isDemo: boolean;

  result: Result;

  spool: string | null;

  used: string | null;

  note: string | null;
}

export function resultOf(print: PrintData): Result {
  const good = print.contents.reduce((sum, content) => sum + (content.good ?? 0), 0);
  const copies = print.contents.reduce((sum, content) => sum + content.copies, 0);
  const fits = print.contents.map((content) => content.fit);

  switch (print.owner_result) {
    case 'good': {
      const fit = fits.includes('poor_fit')
        ? ', doesn’t fit'
        : fits.includes('fit_confirmed')
          ? ', fits'
          : '';

      return { kind: 'ok', icon: 'check', words: `Good${fit}` };
    }
    case 'partly_good':
      return { kind: 'warn', icon: 'warn', words: `Partly good, ${good} of ${copies}` };
    case 'failed':
      return { kind: 'bad', icon: 'x', words: 'Failed' };
    case 'cancelled':
      return { kind: 'none', icon: 'x', words: 'Cancelled' };
    default:
      return { kind: 'none', icon: 'q', words: 'Result unknown' };
  }
}

function usedText(row: PrintRowData): string {
  const grams = formatGramsAmount(row.used_g, 'used');

  if (grams === null) {
    return 'Unknown';
  }

  return row.used_is_minimum ? `At least ${grams}` : grams;
}

@Component({
  selector: 'app-earlier-prints',
  imports: [DemoMark, RouterLink, Status],
  host: { class: 'col g16' },
  template: `
    <div class="row sp">
      <h2 class="t2">Earlier prints</h2>
      <a class="link" [routerLink]="links.prints">All prints</a>
    </div>

    @if (rows().length === 0) {
      <p class="m">No earlier prints yet.</p>
    } @else {
      <table class="t panel max-md:hidden">
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col">Print</th>
            <th scope="col">Result</th>
            <th scope="col">Spool</th>
            <th scope="col" class="r">Used</th>
            <th scope="col">Note</th>
          </tr>
        </thead>

        <tbody>
          @for (row of rows(); track row.id) {
            <tr>
              <td>{{ row.date }}</td>
              <th scope="row">
                <a class="link" [routerLink]="links.print(row.id)">{{ row.name }}</a>
                <app-demo-mark class="ml-2" [demo]="row.isDemo" />
              </th>
              <td>
                <app-status
                  [kind]="row.result.kind"
                  [icon]="row.result.icon"
                  [words]="row.result.words"
                />
              </td>
              <td>{{ row.spool }}</td>
              <td class="r">{{ row.used }}</td>
              <td [class.m]="!row.note">{{ row.note ?? 'None' }}</td>
            </tr>
          }
        </tbody>
      </table>

      <ul class="md:hidden">
        @for (row of rows().slice(0, phoneRows); track row.id) {
          <li class="border-line border-b">
            <a class="row g12 py-3" [routerLink]="links.print(row.id)">
              <span class="grow">
                <b>{{ row.name }}</b>
                <app-demo-mark class="ml-2" [demo]="row.isDemo" />
                <span class="s m block">{{ row.date }}</span>
                <app-status
                  [kind]="row.result.kind"
                  [icon]="row.result.icon"
                  [words]="row.result.words"
                />
              </span>

              <span class="s b">{{ row.used }}</span>
            </a>
          </li>
        }
      </ul>
    }
  `,
})
export class EarlierPrints {
  readonly prints = input.required<readonly PrintData[]>();

  private readonly api = inject(ApiClient);

  protected readonly links = printerLinks;

  protected readonly phoneRows = PHONE_ROWS;

  private readonly list = createResource({
    params: () => {
      const ids = this.prints().map((print) => print.id);

      return ids.length === 0 ? undefined : ids.join();
    },
    load: () => this.api.get('/api/v1/printer/prints', { query: { limit: ROWS_ASKED } }),
  });

  constructor() {
    keepFresh(this.list);
  }

  protected readonly rows = computed<Row[]>(() => {
    // Blank only while the first answer is on its way.
    const missing = this.list.data() || this.list.problem() ? 'Unknown' : null;
    const listed = new Map(this.list.data()?.items.map((row) => [row.attempt_id, row]));

    return this.prints().map((print) => {
      const row = listed.get(print.id);
      const date = formatDate(print.ended_by ?? print.ended_after ?? print.started_at);

      return {
        id: print.id,
        // "12 Jan", without the year.
        date: date === null ? 'Unknown' : date.slice(0, -5),
        name: row?.model_name ?? printName(print),
        isDemo: print.is_demo,
        result: resultOf(print),
        spool: row?.spools.map((spool) => spool.label).join(', ') || missing,
        used: row ? usedText(row) : missing,
        note: print.notes,
      };
    });
  });
}
