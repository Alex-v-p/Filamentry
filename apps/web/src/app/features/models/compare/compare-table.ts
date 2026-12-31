import { Component, computed, input } from '@angular/core';

import { Status } from '../../../shared/ui/feedback';
import type { CompareAmount, Comparison } from './compare-types';
import {
  amountText,
  differenceText,
  isRealDifference,
  isTwoModels,
  resultWords,
  rowTitle,
  shownRows,
  sideName,
} from './compare-words';

interface Cell {
  text: string;
  isUnknown: boolean;
  status: ReturnType<typeof resultWords> | null;
}

function cellOf(amount: CompareAmount | null): Cell {
  return {
    text: amountText(amount),
    isUnknown: ['unknown', 'no_good_print', 'no_estimate'].includes(amount?.kind ?? ''),
    status: amount?.kind === 'result' ? resultWords(amount.result) : null,
  };
}

/** What differs, row by row: a table on a wide window, a list on a phone (boards A8 and M25). */
@Component({
  selector: 'app-compare-table',
  imports: [Status],
  host: { class: 'block' },
  template: `
    @if (isPhone()) {
      <ul class="panel px-4 py-0.5">
        @for (row of rows(); track row.key; let isFirst = $first) {
          <li class="col g2 py-3.5" [class.border-t]="!isFirst" [class.border-line]="!isFirst">
            <p class="s m">{{ row.title }}</p>

            @for (side of [row.left, row.right]; track $index) {
              @if (side.text) {
                <p class="wrap-anywhere">
                  {{ labels()[$index] }}:

                  @if (side.status; as status) {
                    <app-status [kind]="status.kind" [icon]="status.icon" [words]="status.words" />
                  } @else {
                    <span [class.m]="side.isUnknown">{{ side.text }}</span>
                  }
                </p>
              }
            }

            @if (row.difference) {
              <p class="s" [class]="row.isReal ? 'b' : 'm'">{{ row.difference }}</p>
            }
          </li>
        }
      </ul>
    } @else {
      <table class="t panel">
        <thead>
          <tr>
            <th scope="col" class="w-[22%]">Compared</th>
            <th scope="col" class="w-[26%]">{{ names()[0] }}</th>
            <th scope="col" class="w-[26%]">{{ names()[1] }}</th>
            <th scope="col" class="w-[26%]">Difference</th>
          </tr>
        </thead>

        <tbody>
          @for (row of rows(); track row.key) {
            <tr>
              <th scope="row">{{ row.title }}</th>

              @for (side of [row.left, row.right]; track $index) {
                <td class="wrap-anywhere" [class.m]="side.isUnknown">
                  @if (side.status; as status) {
                    <app-status [kind]="status.kind" [icon]="status.icon" [words]="status.words" />
                  } @else {
                    {{ side.text }}
                  }
                </td>
              }

              <td>
                <span [class]="row.isReal ? 'b' : 'm'">{{ row.difference }}</span>
              </td>
            </tr>
          }
        </tbody>
      </table>
    }
  `,
})
export class CompareTable {
  readonly comparison = input.required<Comparison>();

  readonly isPhone = input(false);

  protected readonly names = computed(() => {
    const comparison = this.comparison();
    const withModel = isTwoModels(comparison);

    return [sideName(comparison.left, withModel), sideName(comparison.right, withModel)];
  });

  /** Short on a phone, where every value stands on its own line. */
  protected readonly labels = computed(() => {
    const comparison = this.comparison();

    return isTwoModels(comparison) ? this.names() : [comparison.left.label, comparison.right.label];
  });

  protected readonly rows = computed(() =>
    shownRows(this.comparison()).map((row) => ({
      key: row.key,
      title: rowTitle(row, this.comparison()),
      left: cellOf(row.left),
      right: cellOf(row.right),
      difference: differenceText(row.difference),
      isReal: isRealDifference(row.difference),
    })),
  );
}
