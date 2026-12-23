import { Injectable, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Subject } from 'rxjs';

/**
 * The search field's slot in the shell. The field is in the header (or on the phone's library
 * page); the library gives it its behaviour through this service.
 */
@Injectable({ providedIn: 'root' })
export class ShellSearch {
  private readonly router = inject(Router);

  private readonly value = signal('');

  private readonly submissions = new Subject<string>();

  private readonly clearings = new Subject<void>();

  private field: HTMLInputElement | null = null;

  private focusWhenShown = false;

  readonly text = this.value.asReadonly();

  /** Enter in the field. A search always opens the library. */
  readonly submitted = this.submissions.asObservable();

  readonly cleared = this.clearings.asObservable();

  setText(text: string): void {
    this.value.set(text);
  }

  submit(): void {
    if (this.router.url.split('?')[0] !== '/') {
      void this.router.navigateByUrl('/');
    }

    this.submissions.next(this.value());
  }

  clear(): void {
    this.value.set('');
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
