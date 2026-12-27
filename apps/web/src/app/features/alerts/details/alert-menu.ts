/** The three dots of an alert: in the drawer and on the review page (C19.7, C17.6). */
import { MenuEntry, SurfaceOpener, openMenu } from '../../../shared/ui/surface';
import type { AlertActions } from '../data/alert-actions';
import { alertLinks } from '../data/alert-links';
import type { InboxDetail } from '../data/alert-types';
import { openMuteDialog } from './mute-dialog';

export interface AlertMenu {
  alert: InboxDetail;

  origin: HTMLElement;

  actions: AlertActions;

  surfaces: SurfaceOpener;

  /** After muting, the drawer or review closes to the inbox. */
  muted: () => void;
}

export function openAlertMenu({ alert, origin, actions, surfaces, muted }: AlertMenu): void {
  const kept = alert.pictures.filter((picture) => picture.gone_at === null).length;
  const entries: MenuEntry[] = [
    {
      text: alert.is_new ? 'Mark as seen' : 'Mark as new',
      run: () => actions.mark([alert], alert.is_new),
    },
    {
      text: 'Mute this kind',
      hint: 'Choose for how long',
      run: async () => {
        if (await openMuteDialog(surfaces, alert.kind, origin)) {
          muted();
        }
      },
    },
    { text: 'Show in activity', link: alertLinks.activityOf(alert.id) },
  ];

  if (alert.attempt_id) {
    entries.push({ text: 'Show the print', link: alertLinks.print(alert.attempt_id) });
  }

  if (kept) {
    entries.push('separator', {
      text: 'Delete the pictures',
      danger: true,
      run: () => actions.deletePictures(alert.id, kept, alert.pictures_in_trial, origin),
    });
  }

  openMenu(surfaces, { title: `More for ${alert.title}`, origin, entries });
}
