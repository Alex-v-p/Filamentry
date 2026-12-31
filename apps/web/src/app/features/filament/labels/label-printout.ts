/**
 * What the browser prints: pages of exactly the paper's size and nothing else. It moves itself to
 * the end of the body, so that every menu and the rest of the app can be left out in print.
 */
import {
  Component,
  DOCUMENT,
  DestroyRef,
  ElementRef,
  ViewEncapsulation,
  afterNextRender,
  effect,
  inject,
  input,
} from '@angular/core';

import type { SpoolLabel } from './label-data';
import { LabelPageView } from './label-page-view';
import type { LabelPage, Sheet } from './label-sheets';

@Component({
  selector: 'app-label-printout',
  imports: [LabelPageView],
  encapsulation: ViewEncapsulation.None,
  host: { class: 'label-printout' },
  styles: `
    .label-printout {
      display: none;
    }

    @media print {
      html,
      body {
        margin: 0 !important;
        padding: 0 !important;
        background: white !important;
      }

      body > *:not(.label-printout) {
        display: none !important;
      }

      .label-printout {
        display: block;
        --mm: 1mm;
      }

      .label-printout app-label-page {
        break-after: page;
      }

      .label-printout app-label-page:last-child {
        break-after: auto;
      }
    }
  `,
  template: `
    @for (page of pages(); track $index) {
      <app-label-page [sheet]="sheet()" [page]="page" [showsOutlines]="false" />
    }
  `,
})
export class LabelPrintout {
  readonly sheet = input.required<Sheet>();

  readonly pages = input.required<readonly LabelPage<SpoolLabel>[]>();

  constructor() {
    const document = inject(DOCUMENT);
    const host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
    const paper = document.createElement('style');

    effect(() => {
      const { pageWidth, pageHeight } = this.sheet();

      paper.textContent = `@page { size: ${pageWidth}mm ${pageHeight}mm; margin: 0; }`;
    });

    document.head.append(paper);
    afterNextRender(() => document.body.append(host));

    inject(DestroyRef).onDestroy(() => {
      paper.remove();
      host.remove();
    });
  }
}
