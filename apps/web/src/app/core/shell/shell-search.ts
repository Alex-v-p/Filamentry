import { Injectable, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { BehaviorSubject, Observable, Subject, filter } from 'rxjs';

import { SEARCH_SUGGESTIONS } from './search-suggestions';

/**
 * The search field's slot in the shell. The field is in the header (or on the phone's library
 * page); the library gives it its behaviour through this service.
 */
@Injectable({ providedIn: 'root' })
export class ShellSearch {
  private readonly router = inject(Router);

  private readonly suggestions = inject(SEARCH_SUGGESTIONS);

  private readonly value = signal('');

  /** The search that no one has taken yet: the library may not be there when Enter is pressed. */
  private readonly pending = new BehaviorSubject<string | null>(null);

  private readonly clearings = new Subject<void>();

  private field: HTMLInputElement | null = null;

  private focusWhenShown = false;

  readonly text = this.value.asReadonly();

  /**
   * Enter in the field. A search always opens the library. Each search is delivered once, also
   * to a library that starts listening after it was entered.
   */
  readonly submitted = new Observable<string>((subscriber) =>
    this.pending.pipe(filter((text) => text !== null)).subscribe((text) => {
      this.pending.next(null);
      subscriber.next(text);
    }),
  );

  readonly cleared = this.clearings.asObservable();

  setText(text: string): void {
    this.value.set(text);
  }

  /**
   * On "All models" the page takes the words into its address, which keeps its filters. From
   * anywhere else the source says where the search leads.
   */
  submit(): void {
    const words = this.value().trim();
    const path = this.router.url.split('?')[0];

    if (words) {
      this.suggestions.searched(words);
    }

    if (path !== '/') {
      const target = this.suggestions.resultsUrl(this.router.url, words);

      if (target) {
        // The words are in the address already; the page reads them from there.
        void this.router.navigateByUrl(target);
        return;
      }

      void this.router.navigateByUrl('/');
    }

    this.pending.next(this.value());
  }

  clear(): void {
    this.value.set('');
    this.pending.next(null);
    this.clearings.next();
  }

  /**
   * The cross and "Clear search": the words go, and all models show with the filters and the order
   * that are on. Settles once that page is there.
   */
  async showAllModels(): Promise<void> {
    const url = this.router.url;

    if (url.split('?')[0] === '/') {
      this.clear();
      return;
    }

    // Not through `clear`: the page that is being left must not change its own address for it.
    this.value.set('');
    this.pending.next(null);
    await this.router.navigateByUrl(this.suggestions.clearedUrl(url) ?? '/');
  }

  /** `/` and the phone's search icon: the cursor in the field, what is there selected. */
  focus(): void {
    if (this.field) {
      this.field.focus();
      this.field.select();
      return;
    }

    // Only the library has a field on a phone, so go there first.
    this.focusWhenShown = true;
    void this.router.navigateByUrl('/');
  }

  /** For the field itself. Returns the function that unregisters it. */
  register(field: HTMLInputElement): () => void {
    this.field = field;

    if (this.focusWhenShown) {
      this.focusWhenShown = false;
      setTimeout(() => this.focus());
    }

    return () => {
      if (this.field === field) {
        this.field = null;
      }
    };
  }
}
