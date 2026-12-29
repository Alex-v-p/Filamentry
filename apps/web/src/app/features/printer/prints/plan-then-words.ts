/** "Your plan at that time" on One print (D6, J9, J39). */
import type { components } from '../../../core/api/generated/api';
import { calendarDate, formatTime, joinDayAndTime } from '../../../core/format/instant';
import { grams } from '../../../shared/prints/result-form/words';
import { plannerLinks } from '../../planner/data/planner-links';

type Plans = components['schemas']['PlansOfPrintOut'];

type PlanThen = components['schemas']['PlanThenOut'];

function row(
  plan: PlanThen,
  lead: string,
  isRunning: boolean,
  now: number,
  fullDemoDates: boolean,
) {
  const date = calendarDate(plan.accepted_at, now, {
    weekday: false,
    full: plan.is_demo && fullDemoDates,
  });
  const at = joinDayAndTime(date, formatTime(plan.accepted_at)) ?? 'at an unknown time';
  const plates = `${plan.plates} ${plan.plates === 1 ? 'plate' : 'plates'}`;
  const isNow = isRunning && plan.is_accepted_now;

  return {
    plan_id: plan.plan_id,
    is_demo: plan.is_demo,
    text: `${lead}Version ${plan.number}, accepted ${at}. ${plates}, ${grams(plan.reserved_g)} reserved.`,
    link: isNow ? plannerLinks.plan : plannerLinks.version(plan.plan_id),
    linkWords: isNow ? 'Open plan' : 'Open that plan',
  };
}

export function planRows(
  { at_start: start, accepted_during: during }: Plans,
  isRunning: boolean,
  now: number,
  fullDemoDates: boolean,
) {
  const rows = start ? [row(start, '', isRunning, now, fullDemoDates)] : [];

  if (during && during.plan_id !== start?.plan_id) {
    rows.push(row(during, 'Accepted during the print: ', isRunning, now, fullDemoDates));
  }

  return rows;
}
