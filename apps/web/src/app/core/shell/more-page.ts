import { Component, computed, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Icon } from '../../shared/ui/icon/icon';
import { jobLine } from './job-line';
import { KeyboardShortcuts } from './keyboard-shortcuts';
import { MENU_ENTRIES } from './menu-entries';
import { ARCHIVED_COUNT, BACKGROUND_JOBS } from './shell-sources';
import { SignOut } from './sign-out';
import { Viewport } from './viewport';

/** The phone's More tab: the items of the header menu, as a page. */
@Component({
  selector: 'app-more-page',
  imports: [Icon, RouterLink],
  templateUrl: './more-page.html',
  host: { class: 'flex flex-col gap-6' },
})
export class MorePage {
  private readonly jobs = inject(BACKGROUND_JOBS);

  protected readonly shortcuts = inject(KeyboardShortcuts);

  protected readonly signingOut = inject(SignOut);

  protected readonly viewport = inject(Viewport);

  protected readonly archived = inject(ARCHIVED_COUNT).count;

  protected readonly entries = MENU_ENTRIES;

  protected readonly job = computed(() => jobLine(this.jobs.running()));
}
