/** The list on a computer, with the used up spools after it (A12, H14, H38). */
import { NgTemplateOutlet } from '@angular/common';
import { Component, TemplateRef, computed, inject, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Connection, OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { Status } from '../../../shared/ui/feedback';
import { SpoolGlyph } from '../../../shared/ui/filament';
import { Icon } from '../../../shared/ui/icon/icon';
import type { Selection } from '../../../shared/ui/lists';
import { DemoMark } from '../../../shared/ui/numbers';
import { filamentLinks } from '../data/filament-links';
import type { FilamentList, SpoolRef } from '../data/filament-types';
import { onSpoolText } from '../text/amount-text';
import { kindText, usedUpDate } from './row-words';
import type { RowView } from './row-view';

type UsedUpRow = FilamentList['used_up'][number];

@Component({
  selector: 'app-spool-table',
  imports: [DemoMark, Icon, NgTemplateOutlet, RouterLink, SpoolGlyph, Status],
  host: { class: 'block' },
  template: `
    <table class="t panel w-full">
      <thead>
        <tr>
          @if (selection().selecting()) {
            <th scope="col" class="w-[5%]">
              <label class="check">
                <input
                  type="checkbox"
                  [attr.aria-label]="'Select all ' + rows().length + ' spools'"
                  [checked]="isAllSelected()"
                  [indeterminate]="selection().count() > 0 && !isAllSelected()"
                  (change)="selectAll()"
                />
              </label>
            </th>
          }

          <th scope="col" class="w-[27%]">Spool</th>
          <th scope="col" class="r w-[15%]">On the spool</th>
          <th scope="col" class="r w-[13%]">Reserved</th>
          <th scope="col" class="r w-[13%]">Free to use</th>
          <th scope="col" class="w-[21%] min-[1100px]:pl-10!">Last weighed</th>

          <th scope="col" class="w-[11%]">
            <span class="sr">Actions</span>
          </th>
        </tr>
      </thead>

      <tbody>
        @for (view of rows(); track view.row.spool.id) {
          <tr [class.bg-selected]="selection().ids().has(view.row.spool.id)">
            @if (selection().selecting()) {
              <td>
                <label class="check">
                  <input
                    type="checkbox"
                    [attr.aria-label]="'Select ' + view.row.spool.label"
                    [checked]="selection().ids().has(view.row.spool.id)"
                    (change)="toggle(view.row.spool.id)"
                  />
                </label>
              </td>
            }

            <th scope="row">
              <span class="row g12">
                <app-spool-glyph
                  [colour]="view.row.spool.colour_hex"
                  [netGrams]="view.netGrams"
                  [reservedGrams]="view.reservedGrams"
                />

                <span class="min-w-0 wrap-anywhere">
                  <a
                    class="b"
                    [attr.data-spool]="view.row.spool.id"
                    [routerLink]="link(view.row.spool)"
                  >
                    {{ view.row.spool.label }}
                  </a>

                  <span class="m font-normal">{{ view.row.spool.code }}</span>
                  <app-demo-mark [demo]="view.row.spool.is_demo" />

                  <span class="s m block font-normal">{{ view.kind }}</span>
                </span>
              </span>
            </th>

            <td class="r">
              {{ view.onSpool }}

              @if (view.scale) {
                <span class="s m block">{{ view.scale }}</span>
              }
            </td>

            <td class="r">
              {{ view.reserved }}

              @if (view.wasteNote) {
                <span class="s m block">{{ view.wasteNote }}</span>
              }
            </td>

            <td class="r b">
              @if (view.free.isShort) {
                <app-icon name="warn" [size]="15" />
              }

              {{ view.free.text }}
            </td>

            <td class="min-[1100px]:pl-10!">
              <app-status
                [kind]="view.look.kind"
                [icon]="view.look.icon"
                [words]="view.state.word!"
              />

              <span class="s m block">
                {{ view.state.detail
                }}{{ view.state.beforeRunningPrint ? ', ' + view.state.beforeRunningPrint : '' }}
              </span>
            </td>

            <td class="r">
              <a
                class="btn sm"
                [routerLink]="connection.isOffline() ? null : weigh(view.row.spool).path"
                [queryParams]="weigh(view.row.spool).query"
                [attr.aria-label]="'Weigh ' + view.row.spool.label"
                [attr.tabindex]="connection.isOffline() ? 0 : null"
                [attr.aria-disabled]="connection.isOffline() || null"
                [attr.aria-describedby]="connection.isOffline() ? offlineReason : null"
              >
                Weigh
              </a>
            </td>
          </tr>
        }

        @if (more(); as more) {
          <tr>
            <td [attr.colspan]="selection().selecting() ? 7 : 6">
              <ng-container [ngTemplateOutlet]="more" />
            </td>
          </tr>
        }

        @for (used of usedUp(); track used.spool.id) {
          <tr class="m bg-ground">
            @if (selection().selecting()) {
              <td></td>
            }

            <th scope="row">
              <span class="row g12">
                <app-spool-glyph [colour]="used.spool.colour_hex" [netGrams]="netGrams(used)" />

                <span class="min-w-0 wrap-anywhere">
                  <a class="b" [routerLink]="link(used.spool)">{{ used.spool.label }}</a>
                  <span class="font-normal"> {{ used.spool.code }}</span>
                  <app-demo-mark [demo]="used.spool.is_demo" />

                  <span class="s block font-normal">{{ kind(used.spool) }}</span>
                </span>
              </span>
            </th>

            <td class="r">
              {{ onSpool(used) }}
              <span class="s block">at the end</span>
            </td>

            <td class="r">None</td>
            <td class="r">Not counted</td>

            <td class="min-[1100px]:pl-10!">
              <app-status kind="none" icon="x" words="Used up" />
              <span class="s block">{{ date(used.retired_at) }}</span>
            </td>

            <td class="r">
              <button
                type="button"
                class="btn sm"
                [attr.aria-label]="'Use ' + used.spool.label + ' again'"
                [attr.aria-disabled]="connection.isOffline() || null"
                [attr.aria-describedby]="connection.isOffline() ? offlineReason : null"
                (click)="again(used.spool)"
              >
                Use again
              </button>
            </td>
          </tr>
        }
      </tbody>
    </table>
  `,
})
export class SpoolTable {
  readonly rows = input.required<readonly RowView[]>();

  readonly usedUp = input.required<readonly UsedUpRow[]>();

  readonly selection = input.required<Selection>();

  /** What stands between the rows and the used up ones: "Show 24 more". */
  readonly more = input<TemplateRef<unknown> | null>(null);

  readonly useAgain = output<SpoolRef>();

  protected readonly connection = inject(Connection);

  protected readonly offlineReason = OFFLINE_REASON_ID;

  protected readonly kind = kindText;

  protected readonly date = usedUpDate;

  private readonly ids = computed(() => this.rows().map((view) => view.row.spool.id));

  protected readonly isAllSelected = computed(
    () => this.ids().length > 0 && this.ids().every((id) => this.selection().ids().has(id)),
  );

  protected link(spool: SpoolRef): string {
    return filamentLinks.spool(spool.id);
  }

  protected weigh(spool: SpoolRef) {
    return filamentLinks.weigh(spool.id);
  }

  protected onSpool(used: UsedUpRow): string {
    return onSpoolText(used.amount);
  }

  protected netGrams(used: UsedUpRow): number | null {
    return used.amount.net_g === null ? null : Number(used.amount.net_g);
  }

  protected toggle(id: string): void {
    this.selection().toggle(id, this.ids());
  }

  protected selectAll(): void {
    this.selection().setPage(this.ids(), !this.isAllSelected());
  }

  protected again(spool: SpoolRef): void {
    if (!this.connection.isOffline()) {
      this.useAgain.emit(spool);
    }
  }
}
