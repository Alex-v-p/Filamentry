import { Component, computed, inject, input } from '@angular/core';

import { Viewport } from '../../../core/shell/viewport';
import { exactGrams, takeGrams } from '../forms/preview-grams';
import type { SpoolPageData } from '../forms/plan-words';
import { hasUncountedRow, reservationRows } from './reservation-rows';

@Component({
  selector: 'app-spool-reservations',
  host: { class: 'block empty:hidden' },
  template: `
    @if (rows().length) {
      <section class="col g12" aria-labelledby="reserved-title">
        <h2 id="reserved-title" class="t2">Reserved for your plan</h2>

        @if (viewport.isPhone()) {
          <ul class="panel px-4">
            @for (row of rows(); track $index) {
              <li class="row g12 border-line py-3 not-first:border-t">
                <span class="grow min-w-0">
                  <b class="block wrap-anywhere">{{ row.plate }}</b>

                  @if (row.now) {
                    <span class="s m block">{{ row.now }}</span>
                  }
                </span>

                <span class="text-right">
                  <span class="block">{{ row.reserved }}</span>

                  <span class="s m block">{{ row.estimate }} estimated</span>
                </span>
              </li>
            }
          </ul>
        } @else {
          <div class="overflow-x-auto">
            <table class="t panel">
              <thead>
                <tr>
                  <th scope="col">Plate</th>

                  <th scope="col" class="text-right">Slicer estimate</th>

                  <th scope="col" class="text-right">Reserved</th>

                  @if (hasNow()) {
                    <th scope="col">Now</th>
                  }
                </tr>
              </thead>

              <tbody>
                @for (row of rows(); track $index) {
                  <tr>
                    <th scope="row" class="wrap-anywhere">{{ row.plate }}</th>

                    <td class="text-right">{{ row.estimate }}</td>

                    <td class="text-right">{{ row.reserved }}</td>

                    @if (hasNow()) {
                      <td>{{ row.now }}</td>
                    }
                  </tr>
                }

                @if (rows().length > 1 && together(); as together) {
                  <tr>
                    <th scope="row">Together</th>

                    <td class="text-right">{{ together.estimate }}</td>

                    <td class="text-right">{{ together.reserved }}</td>

                    @if (hasNow()) {
                      <td></td>
                    }
                  </tr>
                }
              </tbody>
            </table>
          </div>
        }

        <p class="s m">Each plate reserves its estimate plus 8 % and 3 g, rounded up.</p>
      </section>
    }
  `,
})
export class SpoolReservations {
  protected readonly viewport = inject(Viewport);

  readonly page = input.required<SpoolPageData>();

  protected readonly rows = computed(() => reservationRows(this.page()));

  protected readonly hasNow = computed(() => this.rows().some((row) => row.now !== ''));

  /** The server's totals; null where they can't be told or wouldn't add up to the rows. */
  protected readonly together = computed(() => {
    const { net_g: net, expected_left_g: expected, reserved_g: reserved } = this.page().amount;

    if (net === null || expected === null || hasUncountedRow(this.page())) {
      return null;
    }

    return { estimate: exactGrams(takeGrams(net, expected)), reserved: exactGrams(reserved) };
  });
}
