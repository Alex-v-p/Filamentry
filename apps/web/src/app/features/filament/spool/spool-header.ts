/** The picture, name and buttons of one spool (H1); on a phone the big figure too (H2). */
import { Component, computed, inject, input } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { DemoState } from '../../../core/demo/demo-state';
import { Viewport } from '../../../core/shell/viewport';
import { SpoolGlyph } from '../../../shared/ui/filament';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers';
import { MenuEntry, Surfaces, openMenu } from '../../../shared/ui/surface';
import { filamentLinks } from '../data/filament-links';
import { SampleClock } from '../data/sample-clock';
import { openEditSpoolDrawer } from '../forms/edit-spool-drawer';
import { openEmptyWeightDialog } from '../forms/empty-weight-dialog';
import { UsedUp, usedUpReason } from '../forms/used-up';
import { onSpoolText } from '../text/amount-text';
import { SpoolData, onSpoolCaption, spoolSentence } from './spool-words';

@Component({
  selector: 'app-spool-header',
  imports: [DemoMark, Icon, RouterLink, SpoolGlyph],
  host: { class: 'col g16' },
  template: `
    @if (!viewport.isPhone()) {
      <nav class="row g8 s" aria-label="Breadcrumb">
        <a class="link" [routerLink]="filament">Filament</a>

        <app-icon name="right" [size]="14" />

        <span class="m">{{ spool().label }}</span>
      </nav>
    }

    <div class="row g16 wrap">
      <app-spool-glyph
        [size]="viewport.isPhone() ? 72 : 120"
        [colour]="spool().colour_hex"
        [netGrams]="drawn(page().amount.net_g)"
        [reservedGrams]="drawn(page().amount.reserved_g) ?? 0"
      />

      <div class="grow min-w-0">
        <div class="row g8 wrap">
          @if (!viewport.isPhone()) {
            <h1 class="t1 wrap-anywhere" data-page-title>{{ spool().label }}</h1>
          }

          <app-demo-mark [demo]="page().spool.is_demo" />
        </div>

        @if (viewport.isPhone()) {
          <p class="num">{{ onSpool() }}</p>

          <p class="s m">{{ caption() }}</p>
        }

        <p class="m">{{ sentence() }}</p>
      </div>

      @if (!viewport.isPhone()) {
        <div class="row g12">
          @if (!page().retired_at) {
            <button type="button" class="btn" (click)="edit()">
              <app-icon name="edit" />
              Edit
            </button>
          }

          <button
            #more
            type="button"
            class="btn icon"
            [attr.aria-label]="'More for ' + spool().label"
            (click)="openMore(more)"
          >
            <app-icon name="more" />
          </button>

          @if (!page().retired_at) {
            <a class="btn pri" [routerLink]="weigh().path" [queryParams]="weigh().query">
              <app-icon name="scale" />
              Weigh this spool
            </a>
          }
        </div>
      }
    </div>

    @if (viewport.isPhone()) {
      @if (!page().retired_at) {
        <a class="btn pri w-full" [routerLink]="weigh().path" [queryParams]="weigh().query">
          <app-icon name="scale" />
          Weigh this spool
        </a>
      }

      <div class="row g12">
        @if (!page().retired_at) {
          <button type="button" class="btn grow" (click)="edit()">
            <app-icon name="edit" />
            Edit
          </button>
        }

        <button
          #phoneMore
          type="button"
          class="btn icon"
          [attr.aria-label]="'More for ' + spool().label"
          (click)="openMore(phoneMore)"
        >
          <app-icon name="more" />
        </button>
      </div>
    }
  `,
})
export class SpoolHeader {
  private readonly surfaces = inject(Surfaces);

  private readonly router = inject(Router);

  private readonly usedUp = inject(UsedUp);

  private readonly demoState = inject(DemoState);

  private readonly sampleClock = inject(SampleClock);

  protected readonly viewport = inject(Viewport);

  readonly data = input.required<SpoolData>();

  protected readonly filament = filamentLinks.filament;

  protected readonly page = computed(() => this.data().page);

  protected readonly spool = computed(() => this.data().spool);

  protected readonly sentence = computed(() => spoolSentence(this.page()));

  protected readonly onSpool = computed(() => onSpoolText(this.page().amount));

  protected readonly caption = computed(() => {
    const fullDates = this.page().spool.is_demo && this.demoState.usesFullDates();

    const measuredAt = this.page().last_weighing?.measured_at;
    const now = this.sampleClock.nowFor(this.page().spool.is_demo, measuredAt);

    return onSpoolCaption(this.page(), now, fullDates);
  });

  protected readonly weigh = computed(() => filamentLinks.weigh(this.spool().id));

  /** Only for the picture; every written amount stays exact. */
  protected drawn(grams: string | null): number | null {
    return grams === null ? null : Number(grams);
  }

  protected edit(): void {
    openEditSpoolDrawer(this.surfaces, { spoolId: this.spool().id, field: null });
  }

  protected openMore(origin: HTMLElement): void {
    openMenu(this.surfaces, {
      title: `More for ${this.spool().label}`,
      heading: this.spool().label,
      origin,
      entries: this.entries(origin),
    });
  }

  private entries(origin: HTMLElement): MenuEntry[] {
    const labels = filamentLinks.labels([this.spool().id]);
    const printLabel: MenuEntry = {
      text: 'Print a label',
      run: () => void this.router.navigate([labels.path], { queryParams: labels.query }),
    };
    const activity: MenuEntry = { text: 'All activity', link: filamentLinks.activity };

    if (this.page().retired_at) {
      // Left out when prints used it: it stays in their history.
      const remove: MenuEntry = {
        text: 'Delete for good',
        run: () => this.usedUp.deleteForGood(this.page().spool, origin),
      };

      return this.page().can_be_deleted ? [printLabel, activity, remove] : [printLabel, activity];
    }

    return [
      printLabel,
      {
        text: 'Change the empty weight',
        run: () => void openEmptyWeightDialog(this.surfaces, { spoolId: this.spool().id, origin }),
      },
      activity,
      {
        text: 'Mark as used up',
        unavailable: this.whyNotUsedUp(),
        run: () => void this.usedUp.mark([this.page().spool]),
      },
    ];
  }

  private whyNotUsedUp(): string | undefined {
    const obstacle = this.page().cannot_be_used_up;

    return obstacle ? usedUpReason(obstacle) : undefined;
  }
}
