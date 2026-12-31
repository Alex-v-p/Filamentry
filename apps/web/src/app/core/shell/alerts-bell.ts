import { Component, Type, booleanAttribute, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Icon } from '../../shared/ui/icon/icon';
import { PhoneForm } from '../../shared/ui/surface/phone-form';
import { Tooltip } from '../../shared/ui/surface/tooltip';
import { ALERT_COUNT, ALERTS_POPOVER, SURFACE_OPENER } from './shell-sources';

/** The bell with alerts that need attention. */
@Component({
  selector: 'app-alerts-bell',
  imports: [Icon, RouterLink, Tooltip],
  template: `
    @if (popover) {
      <button
        type="button"
        class="btn quiet icon relative min-h-11 min-w-11"
        aria-haspopup="dialog"
        [appTooltip]="tooltip()"
        [attr.aria-label]="label()"
        (click)="openPopover($any($event.currentTarget))"
      >
        <app-icon name="bell" />

        @if (badge(); as mark) {
          <span [class]="badgeClass" aria-hidden="true">{{ mark }}</span>
        }
      </button>
    } @else {
      <a
        class="btn quiet icon relative min-h-11 min-w-11"
        routerLink="/alerts"
        [appTooltip]="tooltip()"
        [attr.aria-label]="label()"
      >
        <app-icon name="bell" />

        @if (badge(); as mark) {
          <span [class]="badgeClass" aria-hidden="true">{{ mark }}</span>
        }
      </a>
    }
  `,
  host: { class: 'inline-flex' },
})
export class AlertsBell {
  /** `null` while the actionable count is still unknown. */
  readonly count = input.required<number | null>();

  readonly mutedFailures = input(0);

  /**
   * Opens the newest alerts in a popover, once there is something to open. On a phone the bell
   * goes to the Alerts page instead (D7).
   */
  readonly opensPopover = input(false, { transform: booleanAttribute });

  protected readonly badgeClass =
    'absolute top-1 right-1 h-[18px] min-w-[18px] rounded-full bg-ink px-[3px] ' +
    'text-center text-xs leading-[18px] text-ground';

  private readonly alertCount = inject(ALERT_COUNT);

  protected readonly badge = computed(() =>
    alertBadge(this.count(), this.alertCount.failed?.() === false),
  );

  protected readonly tooltip = computed(() => alertsTooltip(this.count(), this.mutedFailures()));

  protected readonly label = computed(() => alertsLabel(this.count(), this.mutedFailures()));

  private readonly popoverContent = inject<Type<unknown> | null>(ALERTS_POPOVER);

  private readonly surfaces = inject(SURFACE_OPENER, { optional: true });

  private readonly phoneForm = inject(PhoneForm);

  /** Read in the template: without content for it the bell stays a link. */
  protected get popover(): Type<unknown> | null {
    const isWanted = this.opensPopover() && !this.phoneForm.isPhone();

    return isWanted && this.surfaces ? this.popoverContent : null;
  }

  protected openPopover(origin: HTMLElement): void {
    this.surfaces?.open(this.popover!, { kind: 'popover', title: 'Alerts', origin });
  }
}

export function alertBadge(count: number | null, loading = false): string | null {
  if (count === null) {
    return loading ? null : '?';
  }

  if (count === 0) {
    return null;
  }

  return count > 9 ? '9+' : String(count);
}

export function alertsLabel(count: number | null, mutedFailures: number): string {
  if (count === null) {
    return 'Alerts, number unknown';
  }

  const muted = mutedFailuresText(mutedFailures);

  if (count === 0) {
    return muted ? `Alerts, ${muted}` : 'Alerts, none to check';
  }

  return muted ? `Alerts, ${count} to check, ${muted}` : `Alerts, ${count} to check`;
}

export function alertsTooltip(count: number | null, mutedFailures: number): string {
  if (count === null) {
    return alertsLabel(count, mutedFailures);
  }

  return mutedFailuresText(mutedFailures) ?? 'Alerts';
}

function mutedFailuresText(failures: number): string | null {
  if (failures === 0) {
    return null;
  }

  return failures === 1 ? '1 failure while muted' : `${failures} failures while muted`;
}
