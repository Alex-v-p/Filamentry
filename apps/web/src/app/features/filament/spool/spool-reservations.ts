import { Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { DemoState } from '../../../core/demo/demo-state';
import { Viewport } from '../../../core/shell/viewport';
import { injectSourceNow } from '../../planner/plates/source-now';
import { filamentLinks } from '../data/filament-links';
import type { SpoolPageData } from '../forms/plan-words';
import { hasUncountedRow, reservationRows } from './reservation-rows';
import { exactGrams } from '../text/amount-text';

@Component({
  selector: 'app-spool-reservations',
  imports: [RouterLink],
  host: { class: 'block empty:hidden' },
  template: `
    @if (rows().length) {
      <section class="col g12" aria-labelledby="reserved-title">
        <div class="row g12">
          <h2 id="reserved-title" class="t2 grow">Reserved for your plan</h2>

          <a class="btn sm" [routerLink]="planLink">Open plan</a>
        </div>

        @if (viewport.isPhone()) {
          <ul class="panel px-4">
            @for (row of rows(); track $index) {
              <li class="row g12 border-line py-3 not-first:border-t">
                <span class="grow min-w-0">
                  <b class="block wrap-anywhere">{{ row.plate }}</b>

                  @if (row.parts) {
                    <span class="s m block wrap-anywhere">{{ row.parts }}</span>
                  }

                  @if (row.starts) {
                    <span class="s m block">Starts {{ row.starts }}</span>
                  }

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

                  @if (hasStarts()) {
                    <th scope="col">Starts</th>
                  }

                  @if (hasNow()) {
                    <th scope="col">Now</th>
                  }
                </tr>
              </thead>

              <tbody>
                @for (row of rows(); track $index) {
                  <tr>
                    <th scope="row" class="wrap-anywhere">
                      {{ row.plate }}

                      @if (row.parts) {
                        <span class="s m block">{{ row.parts }}</span>
                      }
                    </th>

                    <td class="text-right">{{ row.estimate }}</td>

                    <td class="text-right">{{ row.reserved }}</td>

                    @if (hasStarts()) {
                      <td>{{ row.starts }}</td>
                    }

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

                    @if (hasStarts()) {
                      <td></td>
                    }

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

  private readonly demoState = inject(DemoState);

  /** Planned starts go by the clock of the plan, not by that of the spool's last weighing. */
  private readonly sourceNow = injectSourceNow();

  readonly page = input.required<SpoolPageData>();

  protected readonly planLink = filamentLinks.openPlan;

  protected readonly rows = computed(() => {
    const now = new Date(this.sourceNow()).toISOString();

    return reservationRows(this.page(), now, this.demoState.usesFullDates());
  });

  protected readonly hasStarts = computed(() => this.rows().some((row) => row.starts !== ''));

  protected readonly hasNow = computed(() => this.rows().some((row) => row.now !== ''));

  /** The server's totals; null where they can't be told or wouldn't add up to the rows. */
  protected readonly together = computed(() => {
    const { estimated_use_g: estimate, reserved_g: reserved } = this.page().amount;

    if (estimate === null || hasUncountedRow(this.page())) {
      return null;
    }

    return { estimate: `≈${exactGrams(estimate)}`, reserved: exactGrams(reserved) };
  });
}
