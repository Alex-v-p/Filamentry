/** The search with its suggestions (board F11.8). Enter keeps the text as a search. */
import {
  Component,
  DestroyRef,
  ElementRef,
  computed,
  inject,
  input,
  linkedSignal,
  output,
  signal,
} from '@angular/core';
import { _IdGenerator } from '@angular/cdk/a11y';

import { ApiClient } from '../../../core/api/api-client';
import { createResource } from '../../../core/data/resource';
import { SearchListbox } from '../../../core/shell/search-listbox';
import type { SearchGroup, SearchRow } from '../../../core/shell/search-suggestions';
import { SearchField } from '../../../shared/ui/forms/fields/search-field';
import { SEARCH_FROM } from '../data/activity-address';
import type { KnownItem } from '../data/activity-types';

@Component({
  selector: 'app-activity-search',
  imports: [SearchField, SearchListbox],
  host: { class: 'relative block', '(focusout)': 'closeOnLeaving($event)' },
  template: `
    <app-search-field
      label="Search activity"
      placeholder="Search by model, spool or action"
      [value]="text()"
      (valueChange)="type($event)"
      (searched)="search($event)"
    />

    @if (isListShown()) {
      <app-search-listbox
        class="panel absolute inset-x-0 top-full z-20 mt-1 p-1"
        [listId]="listId"
        [groups]="groups()"
        [markedId]="markedId()"
        (chosen)="choose($event)"
      />
    }
  `,
})
export class ActivitySearch {
  /** The search of the address. */
  readonly words = input.required<string>();

  readonly searched = output<string>();

  readonly itemChosen = output<KnownItem>();

  protected readonly listId = inject(_IdGenerator).getId('activity-search-');

  protected readonly text = linkedSignal(() => this.words());

  private readonly asked = signal('');

  private readonly isOpen = signal(false);

  private readonly marked = signal(-1);

  private readonly api = inject(ApiClient);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  private readonly suggestions = createResource<string, KnownItem[]>({
    params: () => (this.asked().length >= SEARCH_FROM ? this.asked() : undefined),
    load: (text) => this.api.get('/api/v1/activity/suggestions', { query: { text } }),
  });

  protected readonly isListShown = computed(
    () => this.isOpen() && this.asked().length >= SEARCH_FROM,
  );

  protected readonly groups = computed<SearchGroup[]>(() => {
    const words = this.asked();
    const items = this.suggestions.data() ?? [];
    const found: SearchGroup = {
      label: 'Go to the history of',
      rows: items.map((item) => ({
        id: item.id,
        label: { text: item.name, ranges: [] },
        code: item.code ?? undefined,
        icon: item.kind === 'spool' ? 'spool' : 'lib',
        isDemo: item.is_demo ?? false,
        run: () => this.itemChosen.emit(item),
      })),
    };
    const everywhere: SearchGroup = {
      label: 'Or search for',
      rows: [
        {
          id: 'all',
          label: { text: `“${words}” in all entries`, ranges: [] },
          icon: 'search',
          searchFor: words,
        },
      ],
    };

    return items.length ? [found, everywhere] : [everywhere];
  });

  /** Nothing is marked until an arrow key is used. */
  protected readonly markedId = computed(() => this.rows()[this.marked()]?.id ?? null);

  private readonly rows = computed(() => this.groups().flatMap((group) => group.rows));

  constructor() {
    // Before the field: its own Enter and Escape would act first.
    const handle = (event: KeyboardEvent) => this.handleKey(event);

    this.element.addEventListener('keydown', handle, true);
    inject(DestroyRef).onDestroy(() => this.element.removeEventListener('keydown', handle, true));
  }

  protected type(text: string): void {
    this.text.set(text);
    this.marked.set(-1);
    this.isOpen.set(true);
  }

  /** The field says this 250 ms after typing, and at once on Enter and on clearing. */
  protected search(text: string): void {
    this.asked.set(text.trim());

    // One character is not a search yet; what was searched stays.
    if (text.trim().length >= SEARCH_FROM || !text.trim()) {
      this.searched.emit(text.trim());
    }
  }

  protected choose(row: SearchRow): void {
    this.isOpen.set(false);
    this.marked.set(-1);

    if (row.run) {
      this.text.set('');
      row.run();
    } else if (row.searchFor !== undefined) {
      this.searched.emit(row.searchFor);
    }
  }

  protected closeOnLeaving(event: FocusEvent): void {
    if (!this.element.contains(event.relatedTarget as Node | null)) {
      this.isOpen.set(false);
    }
  }

  private handleKey(event: KeyboardEvent): void {
    if (!this.isListShown()) {
      return;
    }

    const row = this.rows()[this.marked()];

    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      const step = event.key === 'ArrowDown' ? 1 : -1;
      const count = this.rows().length;

      this.marked.update((marked) =>
        marked < 0 && step < 0 ? count - 1 : (marked + step + count) % count,
      );
    } else if (event.key === 'Enter' && row) {
      this.choose(row);
    } else if (event.key === 'Escape') {
      this.isOpen.set(false);
    } else {
      if (event.key === 'Enter') {
        this.isOpen.set(false);
      }

      return;
    }

    event.preventDefault();
    event.stopPropagation();
  }
}
