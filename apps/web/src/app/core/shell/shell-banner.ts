import { Component, computed, input, output } from '@angular/core';

import { formatAge } from '../format/age';
import { formatTime } from '../format/instant';
import { GuideLink } from '../../features/guide/guide-link';
import { Button } from '../../shared/ui/button/button';
import { PageBanner } from '../../shared/ui/feedback/page-banner';
import { ConnectionState, OFFLINE_REASON_ID } from './connection';
import type { PageLine } from './page-info';

/** Relative times move every 30 s: docs/design/D0.md, "Numbers and dates". */
const AGE_STEP_MS = 30_000;

export type ShellBannerKind = 'unreachable' | 'back-online' | 'not-private' | null;

/** Only the first of "not reachable" and "not private" is shown. */
export function bannerFor(connection: ConnectionState, isNotPrivate: boolean): ShellBannerKind {
  if (connection === 'offline') {
    return 'unreachable';
  }

  if (connection === 'back') {
    return 'back-online';
  }

  return isNotPrivate ? 'not-private' : null;
}

/** The lines under the header: the app's own banner, then the page's line. */
@Component({
  selector: 'app-shell-banner',
  imports: [Button, GuideLink, PageBanner],
  templateUrl: './shell-banner.html',
  // No box of its own: the offline banner sticks within the whole shell.
  host: { class: 'contents' },
})
export class ShellBanner {
  readonly connection = input.required<ConnectionState>();

  readonly notPrivate = input(false);

  readonly loadedAt = input<number | null>(null);

  readonly nowMs = input.required<number>();

  readonly line = input<PageLine>();

  /** Something turned out not to be stored, so not everything is up to date. */
  readonly hasUnsaved = input(false);

  readonly underTitleBar = input(false);

  readonly tryNow = output<void>();

  protected readonly reasonId = OFFLINE_REASON_ID;

  protected readonly banner = computed(() => bannerFor(this.connection(), this.notPrivate()));

  /** `"18:16, 4 min ago"`; `null` when nothing was ever loaded. */
  protected readonly loaded = computed(() => {
    const loadedAt = this.loadedAt();

    if (loadedAt === null) {
      return null;
    }

    const instant = new Date(loadedAt).toISOString();
    const steps = Math.floor((this.nowMs() - loadedAt) / AGE_STEP_MS);

    return `${formatTime(instant)}, ${formatAge(instant, loadedAt + steps * AGE_STEP_MS)}`;
  });

  protected readonly lineUnavailable = computed(
    () => this.connection() === 'offline' && !!this.line()?.action?.needsConnection,
  );
}
