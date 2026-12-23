import { Component, computed, inject, input } from '@angular/core';

import { SessionStore } from '../../core/auth/session-store';
import { BrandMark } from '../../core/shell/brand-mark';
import { PageBanner } from '../../shared/ui/feedback/page-banner';
import { GuideLink } from '../guide/guide-link';

/** The frame of the pages before the app: the brand and one centred column, without a header. */
@Component({
  selector: 'app-entrance',
  imports: [BrandMark, GuideLink, PageBanner],
  host: { class: 'col min-h-dvh' },
  template: `
    @if (isNotPrivate()) {
      <app-page-banner kind="warn" icon="lock">
        <b>This connection isn’t private.</b> Others on your network could read what you send.

        <app-guide-link bannerAction section="https" look="small">How to fix this</app-guide-link>
      </app-page-banner>
    }

    <main class="grid grow place-items-center px-4 py-12">
      <div class="col g32 w-full" [style.max-width.px]="width()">
        <span class="row g8 t3">
          <app-brand-mark />

          Filamentry
        </span>

        <ng-content />
      </div>
    </main>
  `,
})
export class Entrance {
  readonly width = input(400);

  private readonly session = inject(SessionStore);

  protected readonly isNotPrivate = computed(() => !!this.session.session()?.insecure_cookie);
}
