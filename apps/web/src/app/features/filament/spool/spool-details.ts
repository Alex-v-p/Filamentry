import { Component, computed, inject, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Viewport } from '../../../core/shell/viewport';
import { FilamentDot } from '../../../shared/ui/filament';
import { Icon } from '../../../shared/ui/icon/icon';
import { MovesFocusOn, Surfaces } from '../../../shared/ui/surface';
import { filamentLinks } from '../data/filament-links';
import { SampleClock } from '../data/sample-clock';
import { openEmptyWeightDialog } from '../forms/empty-weight-dialog';
import { reservedText } from '../text/amount-text';
import { freeText } from '../text/free-text';
import { costText, emptySpoolText, priceText } from './detail-words';
import { slotStays } from './slot-stays';
import { SpoolData, freeCaption, hasDifferentFreeAmount, reservedPlates } from './spool-words';

const MOST_STAYS = 5;

@Component({
  selector: 'app-spool-details',
  imports: [FilamentDot, Icon, MovesFocusOn, RouterLink],
  host: { class: 'col g24' },
  template: `
    <section class="col g12" aria-labelledby="details-title">
      <h2 id="details-title" class="t2">Details</h2>

      <dl class="kv">
        @if (viewport.isPhone()) {
          <dt>Reserved</dt>

          <dd>{{ reserved() }}</dd>

          @if (showFree()) {
            <dt>Free to use</dt>

            <dd>
              {{ free() }}

              @if (freeNote(); as note) {
                <span class="s m block">{{ note }}</span>
              }
            </dd>
          }
        }

        <dt>Short code</dt>

        <dd>{{ spool().code }}</dd>

        <dt>Material</dt>

        <dd>{{ spool().material ?? 'Unknown' }}</dd>

        <dt>Colour</dt>

        <dd class="row g8">
          <app-filament-dot [colour]="spool().colour_hex" />
          {{ spool().colour_name ?? 'Unknown' }}
        </dd>

        <dt>Brand</dt>

        <dd [class.m]="!spool().brand">{{ spool().brand ?? 'Unknown' }}</dd>

        @if (spool().family) {
          <dt>Family</dt>

          <dd>{{ spool().family }}</dd>
        }

        @if (spool().finish) {
          <dt>Finish</dt>

          <dd>{{ spool().finish }}</dd>
        }

        @if (spool().lot) {
          <dt>Lot</dt>

          <dd>{{ spool().lot }}</dd>
        }

        <dt>Empty spool</dt>

        <dd>
          {{ emptySpool() }}

          @if (!isRetired()) {
            <button type="button" class="link ml-2 min-h-6" (click)="changeEmptyWeight($event)">
              {{ emptyWeightButton() }}
            </button>
          }
        </dd>

        <dt>Price</dt>

        <dd>
          {{ price() }}

          @if (spool().price === null && !isRetired()) {
            <a class="link ml-2" [routerLink]="editPrice().path" [queryParams]="editPrice().query">
              Add
            </a>
          }

          @if (cost(); as cost) {
            <span class="s m block">Optional. {{ cost }}</span>
          }
        </dd>
      </dl>

      <a class="btn sm self-start" [routerLink]="labels().path" [queryParams]="labels().query">
        <app-icon name="file" />
        Print a label
      </a>
    </section>

    <section class="col g12" aria-labelledby="slots-title">
      <h2 id="slots-title" class="t2">Slots it was in</h2>

      @if (stays().length) {
        <ul class="col g12">
          @for (stay of shownStays(); track $index) {
            <li>
              <b class="block">{{ stay.place }}</b>

              <span class="s m">{{ stay.when }}</span>
            </li>
          }
        </ul>

        @if (stays().length > shownStays().length) {
          <button
            type="button"
            class="btn sm self-start"
            appMovesFocusOn
            (click)="showsAll.set(true)"
          >
            Show all
          </button>
        }

        <p class="s m">You set these yourself.</p>
      } @else {
        <p class="s m">Not in a slot yet.</p>
      }
    </section>
  `,
})
export class SpoolDetailsList {
  private readonly sampleClock = inject(SampleClock);

  private readonly surfaces = inject(Surfaces);

  protected readonly viewport = inject(Viewport);

  readonly data = input.required<SpoolData>();

  protected readonly showsAll = signal(false);

  private readonly page = computed(() => this.data().page);

  protected readonly spool = computed(() => this.data().spool);

  protected readonly isRetired = computed(() => !!this.page().retired_at);

  protected readonly reserved = computed(() =>
    reservedText(this.page().amount, reservedPlates(this.page())),
  );

  protected readonly free = computed(() => freeText(this.page().amount).text);

  protected readonly freeNote = computed(() => freeCaption(this.page()));

  protected readonly showFree = computed(() => hasDifferentFreeAmount(this.page()));

  protected readonly emptySpool = computed(() => emptySpoolText(this.spool()));

  protected readonly emptyWeightButton = computed(() => {
    if (this.spool().saved_tare_g === null) {
      return 'Add';
    }

    return this.spool().tare_is_guess ? 'Confirm or change' : 'Change';
  });

  protected readonly price = computed(() => priceText(this.spool()));

  protected readonly cost = computed(() => costText(this.page().last_print));

  protected readonly editPrice = computed(() => filamentLinks.editSpool(this.spool().id, 'price'));

  protected readonly labels = computed(() => filamentLinks.labels([this.spool().id]));

  protected readonly stays = computed(() => slotStays(this.page().slots, this.slotsNow()));

  protected readonly shownStays = computed(() =>
    this.showsAll() ? this.stays() : this.stays().slice(0, MOST_STAYS),
  );

  /** "Now" for the slot history, whose first line is the newest. */
  private slotsNow(): number {
    const newest = this.page().slots[0]?.loaded_from;

    return this.sampleClock.nowFor(this.page().spool.is_demo, newest);
  }

  protected changeEmptyWeight(event: Event): void {
    const origin = event.currentTarget as HTMLElement;

    openEmptyWeightDialog(this.surfaces, { spoolId: this.spool().id, origin });
  }
}
