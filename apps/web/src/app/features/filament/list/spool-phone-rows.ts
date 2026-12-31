/** The list on a phone: the whole row opens the spool, or ticks it while selecting (A15, H34). */
import { NgTemplateOutlet } from '@angular/common';
import { Component, TemplateRef, computed, inject, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Connection, OFFLINE_REASON_ID } from '../../../core/shell/connection';
import { SpoolGlyph } from '../../../shared/ui/filament';
import { Icon } from '../../../shared/ui/icon/icon';
import type { Selection } from '../../../shared/ui/lists';
import { DemoMark } from '../../../shared/ui/numbers';
import { filamentLinks } from '../data/filament-links';
import type { FilamentList, SpoolRef } from '../data/filament-types';
import { usedUpDate, usedUpKindText } from './row-words';
import type { RowView } from './row-view';

type UsedUpRow = FilamentList['used_up'][number];

@Component({
  selector: 'app-spool-phone-rows',
  imports: [DemoMark, Icon, NgTemplateOutlet, RouterLink, SpoolGlyph],
  host: { class: 'block' },
  template: `
    @if (selection().selecting()) {
      <div class="row justify-end">
        <button type="button" class="btn sm quiet" (click)="selectAll()">
          {{ isAllSelected() ? 'Clear these ' : 'Select all ' }}{{ rows().length }}
          {{ isAllSelected() ? '' : 'spools' }}
        </button>
      </div>
    }

    <ul>
      @for (view of rows(); track view.row.spool.id) {
        <li class="border-b border-line">
          @if (selection().selecting()) {
            <label class="check row g12 py-3">
              <input
                type="checkbox"
                [attr.aria-label]="'Select ' + view.row.spool.label"
                [checked]="selection().ids().has(view.row.spool.id)"
                (change)="toggle(view.row.spool.id)"
              />

              <ng-container
                [ngTemplateOutlet]="content"
                [ngTemplateOutletContext]="{ $implicit: view }"
              />
            </label>
          } @else {
            <a
              class="row g12 py-3"
              [attr.data-spool]="view.row.spool.id"
              [routerLink]="link(view.row.spool)"
            >
              <ng-container
                [ngTemplateOutlet]="content"
                [ngTemplateOutletContext]="{ $implicit: view }"
              />

              <app-icon name="right" />
            </a>
          }
        </li>
      }

      @if (more(); as more) {
        <li class="border-b border-line py-3">
          <ng-container [ngTemplateOutlet]="more" />
        </li>
      }

      @for (used of usedUp(); track used.spool.id) {
        <li class="m row g12 border-b border-line bg-ground py-3">
          <a class="row g12 grow" [routerLink]="link(used.spool)">
            <app-spool-glyph
              [colour]="used.spool.colour_hex"
              [netGrams]="used.amount.net_g === null ? null : +used.amount.net_g"
            />

            <span class="min-w-0 grow wrap-anywhere">
              <span class="b">{{ used.spool.label }}</span> {{ used.spool.code }}
              <app-demo-mark [demo]="used.spool.is_demo" />

              <span class="s block">{{ kind(used) }}</span>
              <span class="s block">Used up {{ date(used.retired_at) }}</span>
            </span>
          </a>

          <button
            type="button"
            class="btn sm flex-none"
            [attr.aria-label]="'Use ' + used.spool.label + ' again'"
            [attr.aria-disabled]="connection.isOffline() || null"
            [attr.aria-describedby]="connection.isOffline() ? offlineReason : null"
            (click)="again(used.spool)"
          >
            Use again
          </button>
        </li>
      }
    </ul>

    <ng-template #content let-view>
      <app-spool-glyph
        [colour]="view.row.spool.colour_hex"
        [netGrams]="view.netGrams"
        [reservedGrams]="view.reservedGrams"
      />

      <span class="min-w-0 grow wrap-anywhere">
        <span class="b">{{ view.row.spool.label }}</span>
        <span class="m"> {{ view.row.spool.code }}</span>
        <app-demo-mark [demo]="view.row.spool.is_demo" />

        <span class="s m block">{{ view.kind }}</span>
        <span class="s m block">{{ view.phoneState }}</span>
      </span>

      <span class="r max-w-[45%] flex-none">
        <span class="b">{{ view.onSpool }}</span>

        <span class="s m block">{{ view.phoneReserved }}</span>

        @if (view.wasteNote) {
          <span class="s m block">{{ view.wasteNote }}</span>
        }

        <span class="s m block">
          @if (view.free.isShort) {
            <app-icon name="warn" [size]="15" />
          }

          {{ view.phoneFree }}
        </span>
      </span>
    </ng-template>
  `,
})
export class SpoolPhoneRows {
  readonly rows = input.required<readonly RowView[]>();

  readonly usedUp = input.required<readonly UsedUpRow[]>();

  readonly selection = input.required<Selection>();

  /** What stands between the rows and the used up ones: "Show 24 more". */
  readonly more = input<TemplateRef<unknown> | null>(null);

  readonly useAgain = output<SpoolRef>();

  protected readonly connection = inject(Connection);

  protected readonly offlineReason = OFFLINE_REASON_ID;

  protected readonly date = usedUpDate;

  private readonly ids = computed(() => this.rows().map((view) => view.row.spool.id));

  protected readonly isAllSelected = computed(
    () => this.ids().length > 0 && this.ids().every((id) => this.selection().ids().has(id)),
  );

  protected link(spool: SpoolRef): string {
    return filamentLinks.spool(spool.id);
  }

  protected kind(used: UsedUpRow): string {
    return usedUpKindText(used.spool, used.amount);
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
