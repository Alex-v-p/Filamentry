import { Component, input } from '@angular/core';

import { Icon } from '../icon/icon';
import { IconName } from '../icon/icons';

export type BannerKind = 'warn' | 'bad' | 'none';

/**
 * A line over the full width, under the header: about the whole app, or "This model is archived"
 * about the page. It can't be closed. The message is the content; a button for it is projected
 * with the attribute `bannerAction`.
 */
@Component({
  selector: 'app-page-banner',
  imports: [Icon],
  host: { class: 'block' },
  template: `
    <div
      class="banner px-4 sm:px-6 lg:px-10"
      [class]="kind()"
      [attr.role]="kind() === 'bad' ? 'alert' : 'status'"
    >
      <app-icon [name]="icon()" />

      <span class="grow">
        <ng-content />
      </span>

      <ng-content select="[bannerAction]" />
    </div>
  `,
})
export class PageBanner {
  readonly kind = input.required<BannerKind>();

  readonly icon = input.required<IconName>();
}
