/** How a calculation ended without a proposal to show (boards K24.2 to K24.7). */
import type { CalculationView } from '../data/page-types';

export type NoticeAction = 'longer' | 'again' | 'rules';

export interface Notice {
  title: string;

  text: string;

  action: NoticeAction | null;
}

type Outcome = NonNullable<CalculationView['outcome']>;

/** Outcomes without a page of their own. */
const NOTICES: Partial<Record<Outcome, Notice>> = {
  time_was_up: {
    title: 'No plan found in time',
    text: 'This doesn’t prove it’s impossible. Look longer, or loosen a rule.',
    action: 'longer',
  },
  no_hours: {
    title: 'When can you swap plates?',
    text: 'Your queue stays in order. Add hours if you want a timetable.',
    action: 'rules',
  },
  end_unknown: {
    title: 'No clock times until this print ends',
    text: 'Your queue stays in order. Add an end time if you know it.',
    action: 'again',
  },
  input_changed: {
    title: 'Something changed while it was calculating',
    text: 'Calculate again, so the grams are right.',
    action: 'again',
  },
  nothing_to_plan: {
    title: 'No schedule yet',
    text: 'Check the waiting plates in your queue.',
    action: null,
  },
  no_plan: {
    title: 'No plan is possible',
    text: 'A rule you set can’t be kept for one of the plates.',
    action: 'rules',
  },
};

export function calculationNotice(view: CalculationView): Notice | null {
  if (view.state === 'failed') {
    return {
      title: 'The plan wasn’t calculated',
      text: 'Something went wrong in Filamentry. Your plan is unchanged.',
      action: 'again',
    };
  }

  if (view.outcome === 'no_plan') {
    const name = view.no_plan?.broken[0]?.plate.name;
    const notice = NOTICES.no_plan!;

    return name ? { ...notice, title: `No plan is possible: ${name}` } : notice;
  }

  return view.outcome ? (NOTICES[view.outcome] ?? null) : null;
}
