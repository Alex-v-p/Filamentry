import { Component } from '@angular/core';

/** The sign in front of the name. Always next to the name or a screen-reader name. */
@Component({
  selector: 'app-brand-mark',
  template: `
    <svg width="26" height="26" viewBox="0 0 100 100" aria-hidden="true">
      <circle cx="50" cy="50" r="45" fill="none" stroke="currentColor" stroke-width="8" />

      <path
        d="M50 22a28 28 0 1 0 28 28"
        fill="none"
        stroke="currentColor"
        stroke-width="10"
        stroke-linecap="round"
      />

      <circle cx="50" cy="50" r="9" fill="currentColor" />
    </svg>
  `,
  host: { class: 'inline-flex flex-none' },
})
export class BrandMark {}
