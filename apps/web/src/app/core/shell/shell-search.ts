import { Injectable, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { BehaviorSubject, Observable, Subject, filter } from 'rxjs';

/**
 * The search field's slot in the shell. The field is in the header (or on the phone's library
 * page); the library gives it its behaviour through this service.
 */
@Injectable({ providedIn: 'root' })
export class ShellSearch {
  private readonly router = inject(Router);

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

  submit(): void {
    if (this.router.url.split('?')[0] !== '/') {
      void this.router.navigateByUrl('/');
    }

    this.pending.next(this.value());
  }

  clear(): void {
    this.value.set('');
    this.pending.next(null);
    this.clearings.next();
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
