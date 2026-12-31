/** A change that isn't saved, or that another device made too. */
import { Component, input } from '@angular/core';

import { Note } from '../../../shared/ui/feedback';
import type { DraftStore } from '../data/draft-store';

@Component({
  selector: 'app-draft-notes',
  imports: [Note],
  host: { class: 'col g8 empty:hidden' },
  template: `
    @if (store().notice()) {
      <app-note kind="warn" [heading]="store().notice()" />
    }

    @if (store().notSaved(); as problem) {
      <app-note kind="bad" heading="Your last change isn’t saved" [body]="problem.detail">
        <button noteAction type="button" class="btn sm" (click)="store().flush()">Try again</button>
      </app-note>
    }

    @if (store().conflicts().length > 0) {
      <app-note kind="warn" heading="Changed on another device too" body="Nothing is saved yet.">
        <button noteAction type="button" class="btn sm" (click)="store().settle('mine')">
          Use mine
        </button>

        <button noteAction type="button" class="btn sm" (click)="store().settle('theirs')">
          Use the other
        </button>
      </app-note>
    }
  `,
})
export class DraftNotes {
  readonly store = input.required<DraftStore>();
}
