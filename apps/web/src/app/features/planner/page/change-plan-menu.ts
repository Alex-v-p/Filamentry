/** "Change plan" (board K26.1): the other pages of the planner, and two things to do here. */
import type { MenuEntry } from '../../../shared/ui/surface';
import { plannerLinks } from '../data/planner-links';

export interface ChangePlanChoices {
  offline: boolean;

  calculate: () => void;

  remove: () => void;
}

export function changePlanEntries({
  offline,
  calculate,
  remove,
}: ChangePlanChoices): MenuEntry[] {
  const unavailable = offline ? 'Needs a connection' : undefined;

  return [
    { text: 'What to print', icon: 'parts', link: plannerLinks.whatToPrint, unavailable },
    { text: 'Hours and rules', icon: 'clock', link: plannerLinks.rules, unavailable },
    { text: 'Fastest or quieter nights', icon: 'moon', link: plannerLinks.nights, unavailable },
    { text: 'What can I start now?', icon: 'q', link: plannerLinks.startNow },
    { text: 'All projects', icon: 'folder', link: plannerLinks.projects },
    'separator',
    { text: 'Calculate again', icon: 'reset', run: calculate, unavailable },
    { text: 'Earlier versions', icon: 'history', link: plannerLinks.versions },
    'separator',
    { text: 'Remove this plan', icon: 'x', danger: true, run: remove, unavailable },
  ];
}
