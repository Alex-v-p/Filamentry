import { Component, computed, inject, input } from '@angular/core';
import { DomSanitizer } from '@angular/platform-browser';

import { ICONS, IconName } from './icons';

/**
 * A decorative line icon. It is hidden from screen readers, so the control or status next to it
 * always carries the words.
 */
@Component({
  selector: 'app-icon',
  template: `<svg
    class="i"
    viewBox="0 0 24 24"
    aria-hidden="true"
    [style.width.px]="size()"
    [style.height.px]="size()"
    [innerHTML]="paths()"
  ></svg>`,
  host: { class: 'inline-flex flex-none' },
})
export class Icon {
  readonly name = input.required<IconName>();

  readonly size = input<number>();

  private readonly sanitizer = inject(DomSanitizer);

  // Safe: the markup comes from the constant icon list, never from data.
  protected readonly paths = computed(() =>
    this.sanitizer.bypassSecurityTrustHtml(ICONS[this.name()]),
  );
}
