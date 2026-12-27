/**
 * The buttons of the one panel above the headline (D5, "Panels"). Each either goes to a page or
 * does one thing; none of them reaches the printer.
 */
import { printerLinks } from '../../printer/printer-links';
import type { PanelView, CauseCode } from '../data/page-types';
import { plannerLinks } from '../data/planner-links';

export type PanelCommand =
  | { kind: 'calculate'; cause: CauseCode }
  | { kind: 'accept_change'; offer: string }
  | { kind: 'keep_plan'; spoolId: string; weighedAt: string | null }
  | { kind: 'leave_outside'; attemptId: string }
  | { kind: 'link_print'; attemptId: string }
  | { kind: 'enter_end'; attemptId: string }
  | { kind: 'weigh'; spoolId: string }
  | { kind: 'discard_draft' }
  | { kind: 'keep_out'; runId: string }
  | { kind: 'add_to_plan'; runId: string }
  | { kind: 'missed'; runId: string; plannedAt: string; answer: 'not_started' | 'seen' };

export interface PanelButton {
  text: string;

  /** An address in the app, or a command. */
  link?: string;
  command?: PanelCommand;

  primary?: boolean;
}

export function panelButtons(panel: PanelView): PanelButton[] {
  const [plate] = panel.plates;
  const [spool] = panel.spools;
  const attemptId = panel.attempt_id;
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
        ? [{ text: 'Enter when it ends', command: { kind: 'enter_end', attemptId }, primary: true }]
        : [];
    case 'print_outside':
      return attemptId
        ? [
            { text: 'Leave it out of the plan', command: { kind: 'leave_outside', attemptId } },
            { text: 'It’s one of my plates', command: { kind: 'link_print', attemptId } },
          ]
        : [];
    case 'print_outside_linked':
      return attemptId
        ? [{ text: 'Leave it out of the plan', command: { kind: 'leave_outside', attemptId } }]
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
      return [{ text: 'What to print', link: plannerLinks.whatToPrint }];
    case 'new_estimate':
      return [newPlan('new_figures', 'Calculate again')];
    case 'which_spool': {
      const slot = panel.facts['slot'] as number | null | undefined;

      return [
        {
          text: 'Choose the spool',
          link: slot ? printerLinks.slot(slot) : printerLinks.confirm,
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
            { text: 'Mark as started', link: plannerLinks.plates, primary: true },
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
      return [{ text: 'What to print', link: plannerLinks.whatToPrint }];
    case 'no_old_estimate':
      return [{ text: 'What to print', link: plannerLinks.whatToPrint }];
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
