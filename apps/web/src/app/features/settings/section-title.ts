import { Directive, ElementRef, afterNextRender, inject, input, Injector } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute } from '@angular/router';

/**
 * The title of a section. When the address names the section, it is scrolled to and gets the focus
 * (D9, "Side list").
 */
@Directive({
  selector: '[appSectionTitle]',
  host: { '[id]': 'appSectionTitle()', tabindex: '-1', class: 'scroll-mt-24' },
})
export class SectionTitle {
  readonly appSectionTitle = input.required<string>();

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  constructor() {
    const injector = inject(Injector);

    inject(ActivatedRoute)
      .fragment.pipe(takeUntilDestroyed())
      .subscribe((fragment) => {
        afterNextRender(
          () => {
            if (fragment === this.appSectionTitle()) {
              this.element.scrollIntoView?.({ block: 'start' });
              this.element.focus({ preventScroll: true });
            }
          },
          { injector },
        );
      });
  }
}
