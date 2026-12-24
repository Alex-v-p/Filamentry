import { Component, computed, inject, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Clock } from '../../../core/format/clock';
import { formatTime } from '../../../core/format/instant';
import { Button } from '../../../shared/ui/button/button';
import { Status } from '../../../shared/ui/feedback/status';
import { FilamentDot } from '../../../shared/ui/filament';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { PhoneForm } from '../../../shared/ui/surface/phone-form';
import { FilamentStore } from '../data/filament-store';
import type { SlotOut } from '../data/filament-types';
import { onSpoolText } from '../text/amount-text';
import { beforePrintText } from '../text/state-text';
import { SlotColourNote } from './slot-colour-note';
import { addressOf, shortMoment, slotName } from './slot-words';

const BUTTON_WORDS = { spool: 'Change spool', empty: 'Load a spool', unknown: 'Set the spool' };

/**
 * One slot or the spool holder: what is in it, since when, and its button. It doesn't navigate:
 * the page says where the spool's name leads and opens the slot drawer.
 */
@Component({
  selector: 'app-slot-card',
  imports: [Button, DemoMark, FilamentDot, RouterLink, SlotColourNote, Status],
  host: {
    class: 'flex h-full flex-col gap-2',
    '(click)': 'openOnPhone($event)',
  },
  template: `
    <div class="row sp g8">
      <p class="b">
        {{ title() }}

        @if (since()) {
          <span class="s m font-normal">{{ since() }}</span>
        }
      </p>

      @if (inUse()) {
        <app-status pill kind="ok" icon="check" [words]="inUse()!" />
      }
    </div>

    @if (place().spool; as spool) {
      <div class="row g12 grow items-start">
        <app-filament-dot
          [colour]="spool.colour_hex"
          [unknownWeight]="place().amount?.net_g === null"
        />

        <div>
          <p>
            @if (spoolLink() && !phone.isPhone()) {
              <a class="link b" [routerLink]="spoolLink()">{{ spool.label }}</a>
            } @else {
              <span class="b">{{ spool.label }}</span>
            }

            <span class="s m"> {{ spool.code }}</span>
            <app-demo-mark class="ml-2" [demo]="spool.is_demo" />
          </p>

          <p class="s m">{{ spool.material }}, {{ spool.colour_name ?? 'Unknown' }}</p>

          @if (amount()) {
            <p>{{ amount() }}</p>
          }

          @if (beforePrint()) {
            <p class="s m">{{ beforePrint() }}</p>
          }
        </div>
      </div>
    } @else {
      <div class="grow">
        <p class="b">{{ place().content === 'empty' ? 'Empty' : 'Unknown' }}</p>

        @if (emptyText()) {
          <p class="s m">{{ emptyText() }}</p>
        }
      </div>
    }

    <app-slot-colour-note
      class="max-md:hidden"
      [place]="place()"
      [printerId]="printerId()"
      [isOffline]="offlineSince() !== null"
      (changeRequested)="changeRequested.emit()"
      (answered)="changed.emit()"
    />

    <button
      appButton
      small
      class="self-start"
      [unavailable]="offlineSince() !== null"
      (click)="changeRequested.emit()"
    >
      {{ buttonWords() }}
    </button>
  `,
})
export class SlotCard {
  readonly place = input.required<SlotOut>();

  /** For "White is right". */
  readonly printerId = input.required<string>();

  /** False: nobody knows which slot is in use now (H11.12). */
  readonly activeIsFresh = input.required<boolean>();

  /** Null without a connection problem; else when "In use" was last known (H22). */
  readonly offlineSince = input<number | null>(null);

  readonly spoolLink = input<string | null>(null);

  readonly changeRequested = output<void>();

  /** Something was saved on the card, so the page reads again. */
  readonly changed = output<void>();

  private readonly clock = inject(Clock);

  private readonly store = inject(FilamentStore);

  protected readonly phone = inject(PhoneForm);

  protected readonly title = computed(() => slotName(addressOf(this.place())));

  protected readonly since = computed(() => {
    const { since, since_unknown } = this.place();

    if (since_unknown) {
      return 'Since unknown';
    }

    return since === null ? null : `since ${shortMoment(since, this.clock.now())}`;
  });

  protected readonly inUse = computed(() => {
    if (!this.place().in_use) {
      return null;
    }

    const offlineSince = this.offlineSince();

    if (offlineSince !== null) {
      return `In use at ${formatTime(new Date(offlineSince).toISOString())}`;
    }

    return this.activeIsFresh() ? 'In use now' : null;
  });

  protected readonly amount = computed(() => {
    const amount = this.place().amount;

    if (!amount) {
      return null;
    }

    const text = onSpoolText(amount);

    return amount.net_g === null || amount.certainty === 'probably_empty' ? text : `${text} left`;
  });

  /** The slots don't say this, so it comes from the row of the list while that shows the spool. */
  protected readonly beforePrint = computed(() => {
    const spoolId = this.place().spool?.id;
    const row = this.store.list.data()?.items.find((item) => item.spool.id === spoolId);

    return row?.is_before_running_print ? beforePrintText('slot', this.offlineSince()) : null;
  });

  protected readonly emptyText = computed(() => {
    const place = this.place();

    if (place.content === 'empty') {
      return place.slot_kind === 'feeder'
        ? 'Nothing loaded'
        : 'Empty. For one spool outside the feeder.';
    }

    const wasNeverSet = place.since === null && !place.since_unknown;

    return wasNeverSet && place.slot_kind === 'feeder' ? 'You haven’t set this one' : null;
  });

  protected readonly buttonWords = computed(() => {
    const place = this.place();

    if (place.slot_kind !== 'feeder' && place.content === 'unknown') {
      return BUTTON_WORDS.empty;
    }

    return BUTTON_WORDS[place.content];
  });

  /** On a phone the whole card opens the slot drawer; its own buttons keep their meaning. */
  protected openOnPhone(event: Event): void {
    const isOwnControl = (event.target as HTMLElement).closest('button, a');

    if (this.phone.isPhone() && !isOwnControl && this.offlineSince() === null) {
      this.changeRequested.emit();
    }
  }
}
