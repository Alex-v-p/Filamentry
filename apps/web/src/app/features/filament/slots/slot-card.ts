import { Component, computed, inject, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Clock } from '../../../core/format/clock';
import { formatTime } from '../../../core/format/instant';
import { Button } from '../../../shared/ui/button/button';
import { Status } from '../../../shared/ui/feedback/status';
import { Icon } from '../../../shared/ui/icon/icon';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { PhoneForm } from '../../../shared/ui/surface/phone-form';
import type { SlotOut } from '../data/filament-types';
import { onSpoolText } from '../text/amount-text';
import { beforePrintText } from '../text/state-text';
import { SlotColourNote } from './slot-colour-note';
import { SlotPicture } from './slot-picture';
import { SlotReviewLink } from './slot-reviews';
import { addressOf, shortMoment, slotName } from './slot-words';

const BUTTON_WORDS = { spool: 'Change spool', empty: 'Load a spool', unknown: 'Set the spool' };

/**
 * One slot or the spool holder: what is in it, since when, and its button. It doesn't navigate:
 * the page says where the spool's name leads and opens the slot drawer.
 */
@Component({
  selector: 'app-slot-card',
  imports: [
    Button,
    DemoMark,
    Icon,
    RouterLink,
    SlotColourNote,
    SlotPicture,
    SlotReviewLink,
    Status,
  ],
  host: {
    class: 'panel flex h-full gap-2 p-3 md:gap-3 md:p-4',
    '[class.flex-col]': '!isHolder()',
    '[class.flex-wrap]': 'isHolder()',
    '[class.items-center]': 'isHolder()',
    '[class.ring-1]': 'inUse() !== null',
    '[class.ring-ink]': 'inUse() !== null',
    '[class.border-ink]': 'inUse() !== null',
    '(click)': 'openOnPhone($event)',
  },
  templateUrl: './slot-card.html',
})
export class SlotCard {
  readonly place = input.required<SlotOut>();

  /** The server's present on the clock of the printer source, which "since" is on too. */
  readonly now = input<string | null>(null);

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

  protected readonly phone = inject(PhoneForm);

  protected readonly title = computed(() => slotName(addressOf(this.place())));

  protected readonly isHolder = computed(() => this.place().slot_kind === 'external');

  protected readonly pictureSize = computed(() =>
    this.isHolder() || this.phone.isPhone() ? 44 : 96,
  );

  protected readonly since = computed(() => {
    const { since, since_unknown } = this.place();

    if (since_unknown) {
      return 'Since unknown';
    }

    if (since === null) {
      return null;
    }

    const now = this.now();

    return `since ${shortMoment(since, now ? Date.parse(now) : this.clock.now())}`;
  });

  /** On a phone "since" stands on its own line. */
  protected readonly sinceAlone = computed(() => capitalized(this.since() ?? ''));

  protected readonly contentWord = computed(() =>
    this.place().content === 'empty' ? 'Empty' : 'Unknown',
  );

  /** The holder without a spool on a phone: "Empty since 18:00. Outside the feeder." */
  protected readonly phoneHolderText = computed(() => {
    const since = this.since();
    const state = since ? `${this.contentWord()} ${uncapitalized(since)}` : this.contentWord();

    return `${state}. Outside the feeder.`;
  });

  protected readonly inUse = computed(() => {
    if (!this.place().in_use) {
      return null;
    }

    const offlineSince = this.offlineSince();

    if (offlineSince !== null) {
      return `In use at ${formatTime(new Date(offlineSince).toISOString())}`;
    }

    if (!this.activeIsFresh()) {
      return null;
    }

    // Half the width of a phone has no room for "now" (A15).
    return this.phone.isPhone() ? 'In use' : 'In use now';
  });

  protected readonly amount = computed(() => {
    const amount = this.place().amount;

    if (!amount) {
      return null;
    }

    const text = onSpoolText(amount);
    const isBare = amount.net_g === null || amount.certainty === 'probably_empty';

    // A phone's card has no room for "left" (A15).
    return isBare || this.phone.isPhone() ? text : `${text} left`;
  });

  protected readonly beforePrint = computed(() =>
    this.place().is_before_running_print ? beforePrintText('slot', this.offlineSince()) : null,
  );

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

function capitalized(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function uncapitalized(text: string): string {
  return text.charAt(0).toLowerCase() + text.slice(1);
}
