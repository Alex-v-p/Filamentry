/**
 * What saved hours or rules mean for the accepted plan, which never changes by itself (D9, F17.12
 * and F17.16).
 */
import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';

import { formatTime, localDay } from '../../../core/format/instant';
import { Surfaces } from '../../../shared/ui/surface';
import { daysBetween, weekday } from '../../../shared/ui/forms/values/local-time';
import { plannerLinks } from '../../planner/data/planner-links';
import { plateName } from '../../planner/plates/plate-row';
import { dayMonth } from '../../planner/text/when-text';
import { Question, ask } from '../ask-dialog';
import type { SettingsView } from './planning-values';

type Effect = NonNullable<SettingsView['plan_effect']>;

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

/** "at 21:13 on Friday", "at 21:13 today", "at an unknown time". */
function atWords(at: string | null, today: string): string {
  const day = localDay(at);
  const time = formatTime(at);

  if (day === null || time === null) {
    return 'at an unknown time';
  }

  if (day === today) {
    return `at ${time} today`;
  }

  // A weekday alone means the coming one.
  const date = daysBetween(today, day) >= 7 ? `, ${dayMonth(day)}` : '';

  return `at ${time} on ${DAYS[weekday(day)]}${date}`;
}

export function namesOfPlates(plates: SettingsView['never_fit']): string {
  const names = plates.map((plate) => `${plate.number} ${plate.name}`.trim());
  const last = names.at(-1) ?? '';

  return names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${last}` : last;
}

/** The dialog for what no longer fits; `go` leads to the planner or to its rules. */
export function planQuestion(view: SettingsView, effect: Effect): Question & { path: string } {
  const stays = 'The plan stays as it is until you make a new one.';
  const stay = 'Leave the plan';
  const makeNew = { go: 'Make a new plan', path: plannerLinks.plan, stay };

  if (effect.reason !== 'prints_at_night') {
    const at = atWords(effect.swap_at ?? effect.starts_at, view.today);

    return {
      ...makeNew,
      title: `Your accepted plan needs you ${at}`,
      paragraphs: [`With the new hours you’re not home then. ${stays}`],
    };
  }

  const about = effect.is_tentative ? 'about ' : '';
  const ends = atWords(effect.ends_at, view.today).replace(/^at /, `at ${about}`);
  const first = `${plateName(effect.plate)} would end ${ends}, while you sleep. ${stays}`;
  const question = {
    ...makeNew,
    title: 'Your accepted plan prints while you sleep',
    paragraphs: [first],
  };

  if (view.never_fit.length === 0) {
    return question;
  }

  const verb = view.never_fit.length > 1 ? 'print' : 'prints';

  return {
    ...question,
    paragraphs: [
      first,
      `No new plan is possible: ${namesOfPlates(view.never_fit)} ${verb} longer than the time ` +
        'between two nights.',
    ],
    go: 'Open planner rules',
    path: plannerLinks.rules,
  };
}

@Injectable({ providedIn: 'root' })
export class PlanEffect {
  private readonly surfaces = inject(Surfaces);

  private readonly router = inject(Router);

  /** Says nothing when the plan still fits, or there is none. */
  async tell(view: SettingsView): Promise<void> {
    if (!view.plan_effect) {
      return;
    }

    const question = planQuestion(view, view.plan_effect);

    if (await ask(this.surfaces, question)) {
      void this.router.navigateByUrl(question.path);
    }
  }
}
