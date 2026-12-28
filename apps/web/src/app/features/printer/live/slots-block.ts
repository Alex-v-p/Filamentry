/** Temperatures and slots: one block, the same in every state of the Printer page. */
import { Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { FilamentDot } from '../../../shared/ui/filament';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { FilamentStore } from '../../filament/data/filament-store';
import { onSpoolText } from '../../filament/text/amount-text';
import { SAMPLE_SLOTS_NOTE } from '../../filament/text/slot-text';
import { printerLinks } from '../printer-links';
import type { LastReadings } from './last-status';
import type { PrinterData as Printer, PrinterPageData, SlotData } from './page-types';
import type { HeadlineState } from './print-headline';
import { celsius, clockTime } from './words';

interface SlotRow {
  key: string;

  number: string;

  address: number | 'holder';

  place: SlotData;

  detail: string | null;

  isInUse: boolean;
}

function detailOf(place: SlotData): string | null {
  const { amount } = place;

  if (!amount) {
    return null;
  }

  const text = onSpoolText(amount);
  const isAtMost = amount.certainty === 'at_most';

  return place.is_before_running_print && !isAtMost ? `${text} before this print` : text;
}

@Component({
  selector: 'app-slots-block',
  imports: [DemoMark, FilamentDot, RouterLink],
  host: { class: 'panel col g16 p-5' },
  template: `
    @if (hasTemperatures()) {
      <dl class="grid grid-cols-2 gap-4">
        <div>
          <dt class="s m">Nozzle</dt>
          <dd class="num">{{ nozzle() }}</dd>
        </div>

        <div>
          <dt class="s m">Bed</dt>
          <dd class="num">{{ bed() }}</dd>
        </div>
      </dl>

      @if (lastKnown(); as last) {
        <p class="s m">{{ last }}</p>
      }

      <hr class="rule" />
    }

    <div>
      <h2 class="t3">Slots</h2>

      @if (slots()?.source === 'demo') {
        <p class="s m">{{ demoSlotsNote }}</p>
      }

      @if (!hasSlots()) {
        <p class="s m">Not supported, set the spool yourself.</p>
      }

      <ul class="col">
        @for (row of rows(); track row.key) {
          <li class="row g12 border-line border-t py-2.5 first:border-t-0">
            <span class="m w-4">{{ row.number }}</span>

            @if (row.place.spool; as spool) {
              <app-filament-dot
                [colour]="spool.colour_hex"
                [unknownWeight]="row.place.amount?.net_g === null"
              />

              <span class="grow">
                <b>{{ spool.label }}</b>
                <span class="s m"> {{ spool.code }}</span>
                <app-demo-mark class="ml-2" [demo]="spool.is_demo" />

                @if (row.detail) {
                  <span class="s m block">{{ row.detail }}</span>
                }
              </span>
            } @else {
              <span class="grow">{{ row.place.content === 'empty' ? 'Empty' : 'Unknown' }}</span>
            }

            @if (row.isInUse) {
              <span class="s m">In use</span>
            }

            @if (isOffline()) {
              <span class="s m" aria-disabled="true">Change</span>
            } @else {
              <a
                class="link s"
                [routerLink]="links.slot(row.address)"
                [attr.aria-label]="
                  row.address === 'holder' ? 'Change the spool holder' : 'Change slot ' + row.number
                "
              >
                Change
              </a>
            }
          </li>
        }
      </ul>
    </div>
  `,
})
export class SlotsBlock {
  readonly page = input.required<PrinterPageData>();

  readonly state = input.required<HeadlineState>();

  /** Nothing the printer said counts as current, also under an ended print. */
  readonly isStatusLost = input.required<boolean>();

  readonly lastReadings = input.required<LastReadings | null>();

  private readonly store = inject(FilamentStore);

  protected readonly links = printerLinks;

  protected readonly slots = this.store.slots;

  protected readonly demoSlotsNote = SAMPLE_SLOTS_NOTE;

  private readonly printer = computed<Printer | null>(() => this.page().printer);

  protected readonly isOffline = computed(() => this.state() === 'app_not_reached');

  protected readonly hasTemperatures = computed(
    () => this.printer()?.nozzle_c.state !== 'unsupported',
  );

  protected readonly hasSlots = computed(() => this.printer()?.channels.state !== 'unsupported');

  protected readonly nozzle = computed(() => this.temperature('nozzle_c'));

  protected readonly bed = computed(() => this.temperature('bed_c'));

  protected readonly lastKnown = computed(() => {
    const last = this.lastReadings();

    return last === null
      ? null
      : `Last known at ${clockTime(last.receivedAt)}: nozzle ${celsius(last.nozzleC)}, bed ${celsius(last.bedC)}`;
  });

  protected readonly rows = computed<SlotRow[]>(() => {
    const slots = this.slots();

    if (!slots) {
      return [];
    }

    const isUseKnown = slots.active_is_fresh && !this.isStatusLost();
    const feeder = this.hasSlots() ? slots.slots : [];
    const hasHolder = slots.holder.content === 'spool' || !this.hasSlots();
    const places = hasHolder ? [...feeder, slots.holder] : feeder;

    return places.map((place) => {
      const address = place.channel ?? 'holder';

      return {
        key: String(address),
        number: place.channel === null ? '' : String(place.channel),
        address,
        place,
        detail: detailOf(place),
        isInUse: place.in_use && isUseKnown,
      };
    });
  });

  constructor() {
    this.store.watchSlots();
  }

  /** A value that isn't fresh is not shown as current. */
  private temperature(name: 'nozzle_c' | 'bed_c'): string {
    const reading = this.printer()?.[name];

    return reading?.state === 'fresh' && !this.isStatusLost() ? celsius(reading.value) : 'Unknown';
  }
}
