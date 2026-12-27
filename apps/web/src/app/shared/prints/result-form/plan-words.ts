/** What a result means for the plan and for the pieces of a build (D6, D10 Q24.19 and Q24.20). */
import { grams, listed } from './words';
import { plannedName } from './planned-words';
import type { ResultEffect } from './api-types';

type PlanEffect = NonNullable<ResultEffect['plan']>;

/** Without the final period, so that a message can carry it too. */
function stillFits(plan: PlanEffect, spools: readonly string[]): string {
  const open = plan.not_sure_because_of[0];

  if (open) {
    return `Your plan still fits, but ${open.name ?? 'another print'} isn’t confirmed yet`;
  }

  if (plan.waste_missing) {
    const weigh = spools.length ? `. Weigh ${listed(spools)}` : '';

    return `Your plan still fits, without colour-change waste${weigh}`;
  }

  if (plan.at_most.length) {
    return `Your plan still fits, but ${listed(plan.at_most)} may hold less`;
  }

  return 'Your plan still fits';
}

function fitSentences(plan: PlanEffect, spools: readonly string[]): string[] {
  if (!plan.has_plan) {
    return [];
  }

  if (plan.still_fits === null) {
    return ['Whether your plan still fits is unknown.'];
  }

  if (plan.still_fits) {
    return [`${stillFits(plan, spools)}.`];
  }

  const short = plan.short.map((one) => {
    const amount = `${one.at_least ? 'at least ' : ''}${grams(one.short_g)}`;

    return `${one.spool_label} is ${amount} short for ${plannedName(one.plate)}.`;
  });
  const without = plan.without_filament.map(
    (one) => `${plannedName(one)} has no filament reserved any more.`,
  );

  return ['Your plan no longer fits.', ...short, ...without, 'Make a new plan after you save.'];
}

function pieceSentences(plan: PlanEffect): string[] {
  const { pieces } = plan;

  if (!pieces) {
    return [];
  }

  const unknown = pieces.plates_unknown
    ? `, unknown for ${pieces.plates_unknown} ${pieces.plates_unknown === 1 ? 'plate' : 'plates'}`
    : '';
  const ready = `${pieces.pieces_ready} of ${pieces.pieces_needed} pieces${unknown}.`;

  if (pieces.back_to_print === null) {
    return [ready, 'How many pieces go back to “still to print” is unknown.'];
  }

  const back = pieces.back_to_print.map((part) => {
    const verb = part.pieces === 1 ? 'goes' : 'go';

    return `${part.pieces} ${part.name ?? 'unnamed part'} ${verb} back to “still to print”.`;
  });

  return [ready, ...back];
}

function waitingSentences(plan: PlanEffect): string[] {
  if (!plan.waiting_for_fit.length) {
    return [];
  }

  const names = plan.waiting_for_fit.map(plannedName);

  return [`${listed(names)} ${names.length === 1 ? 'waits' : 'wait'} for the fit.`];
}

export function planSentences(effect: ResultEffect): string[] {
  const { plan } = effect;

  if (!plan) {
    return [];
  }

  const spools = effect.spools.map((one) => one.spool.label);

  return [...pieceSentences(plan), ...fitSentences(plan, spools), ...waitingSentences(plan)];
}

/** What the message after a save adds about the plan; null when there is nothing to say. */
export function planMessage(effect: ResultEffect | null): string | null {
  const plan = effect?.plan;

  if (!plan?.has_plan || plan.still_fits === null) {
    return null;
  }

  const spools = effect!.spools.map((one) => one.spool.label);

  return plan.still_fits ? stillFits(plan, spools) : 'Your plan no longer fits, make a new plan';
}

/** "2 parts are still to do", after a partly good plate of a build (Q24.20). */
export function stillToDo(effect: ResultEffect | null): string | null {
  const parts = effect?.plan?.pieces?.back_to_print?.length ?? 0;

  if (parts === 0) {
    return null;
  }

  return parts === 1 ? '1 part is still to do' : `${parts} parts are still to do`;
}
