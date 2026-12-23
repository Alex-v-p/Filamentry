import { Component, ElementRef, computed, inject, input, output, signal } from '@angular/core';

import { SuggestedTag } from '../button/chip';

export interface ListedTag {
  name: string;
  /** Proposed by AI or a rule and not accepted yet. */
  isSuggested: boolean;
}

export interface SuggestedTagChoice {
  tag: string;
  /** Where the popover opens. */
  origin: HTMLElement;
}

/** Tags that wrap; after 8 comes "4 more", which opens them in place. */
@Component({
  selector: 'app-tag-list',
  imports: [SuggestedTag],
  host: { class: 'row g6 wrap', tabindex: '-1' },
  template: `
    @for (tag of shown(); track tag.name) {
      @if (tag.isSuggested) {
        <button
          appSuggestedTag
          class="h-auto min-h-7 max-w-full py-0.5 wrap-anywhere hyphens-auto whitespace-normal max-[900px]:min-h-11"
          aria-haspopup="dialog"
          (click)="suggestion.emit({ tag: tag.name, origin: $any($event.currentTarget) })"
        >
          {{ tag.name }}
        </button>
      } @else {
        <span
          class="tag h-auto min-h-7 max-w-full py-0.5 wrap-anywhere hyphens-auto whitespace-normal"
          >{{ tag.name }}</span
        >
      }
    }

    @if (hidden() > 0) {
      <button type="button" class="tag border-0 max-[900px]:h-11" (click)="showAll()">
        {{ hidden() }} more
      </button>
    }
  `,
})
export class TagList {
  readonly tags = input.required<readonly string[]>();

  readonly suggested = input<readonly string[]>([]);

  readonly limit = input(8);

  readonly suggestion = output<SuggestedTagChoice>();

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef);

  private readonly isOpen = signal(false);

  private readonly all = computed<ListedTag[]>(() => [
    ...this.tags().map((name) => ({ name, isSuggested: false })),
    ...this.suggested().map((name) => ({ name, isSuggested: true })),
  ]);

  protected readonly shown = computed(() =>
    this.isOpen() ? this.all() : this.all().slice(0, this.limit()),
  );

  protected readonly hidden = computed(() => this.all().length - this.shown().length);

  protected showAll(): void {
    this.isOpen.set(true);

    // The button disappears, so the focus must not fall back to the page.
    this.element.nativeElement.focus();
  }
}
