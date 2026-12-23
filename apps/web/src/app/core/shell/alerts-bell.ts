import { Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Icon } from '../../shared/ui/icon/icon';

/** The bell with the number of alerts that are not handled yet. */
@Component({
  selector: 'app-alerts-bell',
  imports: [Icon, RouterLink],
  template: `
    <a class="btn quiet icon relative" routerLink="/alerts" [attr.aria-label]="label()">
      <app-icon name="bell" />

      @if (badge(); as number) {
        <span
          class="absolute top-1 right-1 h-[18px] min-w-[18px] rounded-full bg-ink px-[3px] text-center text-xs leading-[18px] text-ground"
          aria-hidden="true"
        >
          {{ number }}
        </span>
      }
    </a>
  `,
  host: { class: 'inline-flex' },
})
export class AlertsBell {
  /** `null` while unknown: then only the bell. */
  readonly count = input.required<number | null>();

  protected readonly badge = computed(() => alertBadge(this.count()));

  protected readonly label = computed(() => {
    const count = this.count();

    if (count === null) {
      return 'Alerts';
    }

    return count === 0 ? 'Alerts, none new' : `Alerts, ${count} new`;
  });
}

export function alertBadge(count: number | null): string | null {
  if (!count) {
    return null;
  }

  return count > 9 ? '9+' : String(count);
}
