import { Component, computed, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Icon } from '../icon/icon';
import { groupThousands } from '../numbers/amounts';
import { pageItems } from './page-items';

/** Page numbers, with the page in the address. Nothing shows when everything fits. */
@Component({
  selector: 'app-pager',
  imports: [Icon, RouterLink],
  templateUrl: './pager.html',
  host: { class: 'block' },
})
export class Pager {
  /** Counts from 1. */
  readonly page = input.required<number>();

  readonly total = input.required<number>();

  readonly pageSize = input(24);

  /** `"prints"` */
  readonly noun = input.required<string>();

  /** The page puts the focus on the list title. */
  readonly pageChange = output<number>();

  protected readonly pageCount = computed(() => Math.ceil(this.total() / this.pageSize()));

  protected readonly items = computed(() => pageItems(this.page(), this.pageCount()));

  protected readonly range = computed(() => {
    const first = (this.page() - 1) * this.pageSize() + 1;
    const last = Math.min(this.total(), this.page() * this.pageSize());
    const [from, to, total] = [first, last, this.total()].map((n) => groupThousands(String(n)));

    return `${from} to ${to} of ${total} ${this.noun()}`;
  });

  protected query(page: number): { page: number | null } {
    return { page: page > 1 ? page : null };
  }
}
