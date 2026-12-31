import { Component, Directive, input } from '@angular/core';

import { blockClicksWhile } from './block-clicks';

/** A yes/no filter or a quick choice, filled when on (P1). */
@Directive({
  selector: 'button[appChip]',
  host: {
    type: 'button',
    class: 'chip',
    '[attr.aria-pressed]': 'on()',
    '[attr.aria-disabled]': 'unavailable() || null',
    '[attr.aria-describedby]': 'unavailable() ? reasonId() : null',
  },
})
export class Chip {
  readonly on = input(false);

  readonly unavailable = input(false);

  /** The text beside it that says why. */
  readonly reasonId = input<string | null>(null);

  constructor() {
    blockClicksWhile(() => this.unavailable());
  }
}

/** A tag opens a search for that tag. */
@Directive({
  selector: 'a[appTag]',
  host: { class: 'tag' },
})
export class Tag {}

/** A tag that was only suggested: dashed until the owner accepts it. */
@Component({
  selector: 'button[appSuggestedTag]',
  host: {
    type: 'button',
    class: 'tag sug',
    '[attr.aria-busy]': 'busy() || null',
    '[attr.aria-disabled]': 'busy() || null',
  },
  template: `
    @if (busy()) {
      <span class="spin size-3.5" aria-hidden="true"></span>
    }

    <ng-content />

    <span class="sr">, suggested</span>
  `,
})
export class SuggestedTag {
  readonly busy = input(false);

  constructor() {
    blockClicksWhile(() => this.busy());
  }
}
