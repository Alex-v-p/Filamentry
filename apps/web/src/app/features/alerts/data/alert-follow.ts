/** What the one button of an alert does: a link to a page, or the result form of the print. */
import type { InboxRow } from './alert-types';
import { alertLinks } from './alert-links';

export type Follow =
  | { use: 'link'; path: string; query?: Record<string, string> }
  | { use: 'result-form'; printId: string }
  | null;

export function followOf(
  row: Pick<InboxRow, 'id' | 'action' | 'action_subject' | 'attempt_id'>,
): Follow {
  const link = (path: string, query?: Record<string, string>): Follow => ({
    use: 'link',
    path,
    query,
  });

  switch (row.action) {
    case 'review':
      return link(alertLinks.review(row.id));
    case 'note_result':
    case 'say_how_it_went':
    case 'enter_filament':
    case 'confirm_print':
      return row.attempt_id ? { use: 'result-form', printId: row.attempt_id } : null;
    case 'show_print':
      return row.attempt_id ? link(alertLinks.print(row.attempt_id)) : null;
    case 'open_printer':
      return link(alertLinks.printer);
    case 'connection_details':
      return link(alertLinks.connection);
    case 'open_plan':
    case 'see_new_plan':
      return link(alertLinks.plan);
    case 'see_fixes':
      return link(alertLinks.fixes);
    case 'weigh_spool': {
      const weigh = alertLinks.weigh(row.action_subject?.id);

      return link(weigh.path, weigh.query);
    }
    case null:
      return null;
  }
}
