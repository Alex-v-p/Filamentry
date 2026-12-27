/* What removing the demo data takes away and what stays, in words (F23.13, F23.14 and F23.22). */
import type { components } from '../../../core/api/generated/api';

export type Removal = components['schemas']['DemoRemovalOut'];

export type Added = components['schemas']['AddedByOwnerOut'];

function counted(count: number, one: string, many = `${one}s`): string {
  return `${count} ${count === 1 ? one : many}`;
}

/** "A, B and C" */
function listed(words: readonly string[]): string {
  return words.length < 2 ? words.join('') : `${words.slice(0, -1).join(', ')} and ${words.at(-1)}`;
}

function capital(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Lines that count 0 are left out. */
export function goesAway(removal: Removal): string {
  const parts = [
    removal.models > 0 ? counted(removal.models, 'sample model') : '',
    removal.archived_models > 0 ? `${removal.archived_models} archived ones` : '',
    removal.spools > 0 ? counted(removal.spools, 'spool') : '',
    removal.has_sample_plan ? '1 plan' : '',
    removal.logged_prints > 0 ? 'all sample prints, also those you logged' : 'all sample prints',
    removal.alerts > 0 ? counted(removal.alerts, 'alert') : '',
    removal.has_sample_hours ? 'the sample hours and dates' : '',
  ].filter(Boolean);

  return capital(listed(parts));
}

export function stays(removal: Removal): string {
  const own = [
    removal.own_models > 0 ? counted(removal.own_models, 'model') : '',
    removal.own_spools > 0 ? counted(removal.own_spools, 'spool') : '',
    removal.own_prints > 0 ? counted(removal.own_prints, 'print') : '',
  ].filter(Boolean);
  const parts = [
    own.length > 0 ? `${listed(own)} of your own` : '',
    removal.has_own_hours ? 'your hours' : '',
    'your settings, password and history',
  ].filter(Boolean);

  return capital(parts.join(', '));
}

export function printerLine(printer: Removal['printer']): string {
  switch (printer) {
    case 'recording':
      return 'The simulated printer is switched off';
    case 'own':
      return 'Your printer stays connected and watched';
    case 'none':
      return 'Stays off';
  }
}

/** One thing of the owner that goes with a sample: "2 weighings of White W-02". */
export function addedLine(added: Added): string {
  if (added.kind === 'plan') {
    return `Your plan, because ${added.name} is in it. Your own models stay.`;
  }

  const parts = [
    added.files > 0 ? counted(added.files, 'file') : '',
    added.revisions > 0 ? counted(added.revisions, 'revision') : '',
    added.estimates > 0 ? counted(added.estimates, 'estimate') : '',
    added.tags > 0 ? counted(added.tags, 'tag') : '',
    added.links > 0 ? counted(added.links, 'link') : '',
    added.weighings > 0 ? counted(added.weighings, 'weighing') : '',
    added.has_note ? 'a note' : '',
    added.has_price ? 'a price' : '',
  ].filter(Boolean);

  return capital(`${listed(parts)} of ${added.name}`);
}

const NAMED = 3;

/** At most 3 things, then "and 2 more". */
export function addedLines(added: readonly Added[]): string[] {
  const lines = added.slice(0, NAMED).map(addedLine);
  const others = added.length - NAMED;

  return others > 0 ? [...lines, `and ${others} more`] : lines;
}
