import { Component, computed, inject, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Icon } from '../../shared/ui/icon/icon';
import { AlertsBell } from './alerts-bell';
import { OFFLINE_REASON_ID } from './connection';
import type { PageAction, PageInfo, PageOverride } from './page-info';

/**
 * The phone's bar: a main page has its title, its own action and the bell; a page inside has the
 * back arrow, its title and its "…".
 */
@Component({
  selector: 'app-phone-top-bar',
  imports: [AlertsBell, Icon, RouterLink],
  templateUrl: './phone-top-bar.html',
  host: { class: 'block' },
})
export class PhoneTopBar {
  readonly page = input.required<PageInfo & PageOverride>();

  readonly alerts = input.required<number | null>();

  readonly offline = input(false);

  readonly searchRequested = output<void>();

  protected readonly reasonId = OFFLINE_REASON_ID;

  protected readonly isMain = computed(() => this.page().kind === 'main');

  protected readonly showsSearch = computed(
    () => this.isMain() && (this.page().search ?? this.page().destination !== 'library'),
  );

  protected readonly showsBell = computed(() => this.isMain() && (this.page().bell ?? true));

  protected isUnavailable(action: PageAction): boolean {
    return this.offline() && !!action.needsConnection;
  }

  protected run(action: PageAction, event: Event): void {
    if (this.isUnavailable(action)) {
      event.preventDefault();
      return;
    }

    action.run?.(event.currentTarget as HTMLElement);
  }
}
