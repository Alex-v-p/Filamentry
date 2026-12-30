/**
 * The buttons of the one panel above the headline (D5, "Panels"). Each either goes to a page or
 * does one thing; none of them reaches the printer.
 */
import { printerLinks } from '../../printer/printer-links';
import type { PanelView, CauseCode, PlateView } from '../data/page-types';
import { addFileFor, plannerLinks, type PlateLink } from '../data/planner-links';

export type PanelCommand =
  | { kind: 'calculate'; cause: CauseCode }
  | { kind: 'accept_change'; offer: string }
  | { kind: 'keep_plan'; spoolId: string; weighedAt: string | null }
  | { kind: 'leave_outside'; attemptId: string }
  | { kind: 'link_print'; attemptId: string }
  | { kind: 'enter_end'; attemptId: string }
  | { kind: 'mark_started'; runId: string }
  | { kind: 'check_figures'; plates: PlateView[] }
  | { kind: 'weigh'; spoolId: string }
  | { kind: 'discard_draft' }
  | { kind: 'keep_out'; runId: string }
  | { kind: 'add_to_plan'; runId: string }
  | { kind: 'missed'; runId: string; plannedAt: string; answer: 'not_started' | 'seen' };

export interface PanelButton {
  text: string;

  /** An address in the app, or a command. */
  link?: string;
  query?: PlateLink['query'];
  command?: PanelCommand;

  primary?: boolean;
}

export function panelButtons(panel: PanelView): PanelButton[] {
  const [plate] = panel.plates;
  const [spool] = panel.spools;
  const attemptId = panel.attempt_id;
  const outside: PanelButton[] = attemptId
    ? [
        { text: 'Link to a plate', command: { kind: 'link_print', attemptId } },
        { text: 'Leave it out of the plan', command: { kind: 'leave_outside', attemptId } },
      ]
    : [];
  const newPlan = (cause: CauseCode, text = 'See the new plan'): PanelButton => ({
    text,
    command: { kind: 'calculate', cause },
    primary: true,
  });

  switch (panel.code) {
    case 'print_failed':
      return attemptId
        ? [
            {
              text: 'Record the failed print',
              link: printerLinks.confirmPrint(attemptId),
              primary: true,
            },
          ]
        : [];
    case 'grams_missing':
      return [
        ...(spool
          ? [
              {
                text: 'Weigh',
                command: { kind: 'weigh', spoolId: spool.spool_id } as const,
                primary: true,
              },
            ]
          : []),
        ...(attemptId ? [{ text: 'Enter grams', link: printerLinks.confirmPrint(attemptId) }] : []),
      ];
    case 'end_unknown':
      return attemptId
        ? [
            {
              text: 'Enter when it ends',
              command: { kind: 'enter_end', attemptId },
              primary: true,
            },
            ...(panel.facts['filename_match'] ? outside : []),
          ]
        : [];
    case 'print_outside':
      return outside;
    case 'print_outside_linked':
      return attemptId
        ? [
            { text: 'Open the print', link: printerLinks.print(attemptId) },
            { text: 'Leave it out of the plan', command: { kind: 'leave_outside', attemptId } },
          ]
        : [];
    case 'away':
      return [newPlan('rules'), { text: 'Hours and rules', link: plannerLinks.rules }];
    case 'rule_broken':
      return [newPlan('rules'), { text: 'Hours and rules', link: plannerLinks.rules }];
    case 'change_after_weighing': {
      const weighedAt = (panel.facts['weighed_at'] as string | null | undefined) ?? null;
      const change: PanelButton = panel.offer
        ? {
            text: 'Accept change',
            command: { kind: 'accept_change', offer: panel.offer },
            primary: true,
          }
        : newPlan('spool_weighed', 'See what you can do');

      return spool
        ? [
            change,
            {
              text: 'Keep my plan',
              command: { kind: 'keep_plan', spoolId: spool.spool_id, weighedAt },
            },
          ]
        : [change];
    }
    case 'print_unlinked':
      return [newPlan('print_unlinked')];
    case 'new_revision':
      return [{ text: 'What to print', link: plannerLinks.whatToPrint }];
    case 'estimate_not_current':
      // Several plates can have both kinds; then the list of plates has a button for each.
      if (panel.facts['state'] === 'not_confirmed') {
        return [checkEstimate(panel.plates)];
      }

      return panel.plates.length === 1
        ? [addFile(plate)]
        : [{ text: 'All plates', link: plannerLinks.plates }];
    case 'new_estimate':
      return [newPlan('new_figures', 'Calculate again')];
    case 'which_spool': {
      const slot = panel.facts['slot'] as number | null | undefined;

      return [
        {
          text: slot || !attemptId ? 'Choose the spool' : 'Open the print',
          link: slot
            ? printerLinks.slot(slot)
            : attemptId
              ? printerLinks.print(attemptId)
              : printerLinks.printer,
          primary: true,
        },
      ];
    }
    case 'visit_missed':
      return plate && panel.planned_at
        ? [
            newPlan('visit_missed', 'See if another order is faster'),
            {
              text: 'Got it',
              command: {
                kind: 'missed',
                runId: plate.run_id,
                plannedAt: panel.planned_at,
                answer: 'seen',
              },
            },
          ]
        : [];
    case 'did_it_start':
      return plate && panel.planned_at
        ? [
            {
              text: 'Mark as started',
              command: { kind: 'mark_started', runId: plate.run_id },
              primary: true,
            },
            {
              text: 'I didn’t start it',
              command: {
                kind: 'missed',
                runId: plate.run_id,
                plannedAt: panel.planned_at,
                answer: 'not_started',
              },
            },
          ]
        : [];
    case 'new_plan_ready':
      return panel.proposal_id
        ? [{ text: 'See it', link: plannerLinks.proposal(panel.proposal_id), primary: true }]
        : [];
    case 'draft':
      return [
        newPlan('plates_changed'),
        { text: 'Discard changes', command: { kind: 'discard_draft' } },
      ];
    case 'figures_to_confirm':
      return [checkEstimate(panel.plates)];
    case 'no_old_estimate':
      return plate ? [addFile(plate)] : [];
    case 'room_in_plan':
      return plate
        ? [
            { text: 'Add to the plan', command: { kind: 'add_to_plan', runId: plate.run_id } },
            { text: 'Keep it left out', command: { kind: 'keep_out', runId: plate.run_id } },
          ]
        : [];
    case 'not_connected':
      return [{ text: 'Mark a plate as started', link: plannerLinks.plates }];
    case 'reminder':
      return spool
        ? [{ text: 'Weigh', command: { kind: 'weigh', spoolId: spool.spool_id }, primary: true }]
        : [];
    case 'later_than_planned':
    case 'longer_print':
    case 'clock_change':
      return [];
  }
}

function checkEstimate(plates: PlateView[]): PanelButton {
  return {
    text: 'Check the estimate',
    command: { kind: 'check_figures', plates },
    primary: true,
  };
}

function addFile(plate: PlateView): PanelButton {
  const { path, query } = addFileFor(plate);

  return { text: 'Add a sliced file', link: path, query, primary: true };
}
