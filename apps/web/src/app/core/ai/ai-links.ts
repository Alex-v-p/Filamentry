import type { Router } from '@angular/router';

import { alertLinks } from '../../features/alerts/data/alert-links';
import { filamentLinks } from '../../features/filament/data/filament-links';
import { NARROWING_NAMES } from '../../features/library/data/library-filters';
import { libraryLinks } from '../../features/library/data/library-links';
import { plannerLinks } from '../../features/planner/data/planner-links';
import { printerLinks } from '../../features/printer/printer-links';
import type { components } from '../api/generated/api';
import { BUILT_PAGES } from '../shell/built-pages';

type Link = components['schemas']['AnswerLink'];

type Filters = components['schemas']['QuestionFilters'];

const QUESTION_FILTERS = new Set<string>(['q', ...NARROWING_NAMES]);

export function allowedQuestionFilter(name: string): boolean {
  return QUESTION_FILTERS.has(name);
}

export const aiLinks = {
  get settings(): string | null {
    return BUILT_PAGES.aiSettings ? '/settings/ai' : null;
  },
  get suggestedTags(): string | null {
    return libraryLinks.suggestedTags;
  },
  run: (id: string) => (BUILT_PAGES.aiRuns ? `/ai/runs/${encodeURIComponent(id)}` : null),
  detection: alertLinks.detection,
  review: alertLinks.review,
  printer: printerLinks.printer,
  connection: printerLinks.connection,
  print: printerLinks.print,
  collection: libraryLinks.collection,
  library: libraryLinks.allModels,

  answer: (router: Router, runId: string | null) =>
    router.createUrlTree([], {
      queryParams: { answer: runId },
      queryParamsHandling: 'merge',
      preserveFragment: true,
    }),

  results: (router: Router, runId: string, filters: Filters) => {
    const entries = filters.filters.filter(({ name }) => allowedQuestionFilter(name));

    return router.createUrlTree([libraryLinks.allModels], {
      queryParams: {
        ...Object.fromEntries(entries.map(({ name, values }) => [name, values])),
        ...(entries.some(({ name }) => name === 'maxg') ? { sort: 'least_filament' } : {}),
        question: runId,
      },
    });
  },
};

/** Only app destinations. A name or link in an answer is never a URL. */
export function answerLink(kind: string, id: string | null, subject?: Link | null): string | null {
  switch (kind) {
    case 'printer':
      return printerLinks.printer;
    case 'planned_print':
    case 'planner':
    case 'plan':
      return plannerLinks.plan;
    case 'plan_fixes':
      return plannerLinks.risk;
    case 'model':
      return id && libraryLinks.model(id);
    case 'collection':
      return id && libraryLinks.collection(id);
    case 'print_to_confirm':
      return id && printerLinks.confirmPrint(id);
    case 'print':
      return id && printerLinks.print(id);
    case 'weigh_spool':
      return id && `${filamentLinks.weigh(id).path}?spool=${encodeURIComponent(id)}`;
    case 'spool':
      return id && filamentLinks.spool(id);
    case 'alert':
      return id && alertLinks.review(id);
    case 'revision':
    case 'fit':
      return id && subject?.kind === 'model'
        ? `${libraryLinks.model(subject.id)}?rev=${encodeURIComponent(id)}`
        : null;
    default:
      return null;
  }
}

export function answerActionLabel(item: Link): string {
  switch (item.kind) {
    case 'plan_fixes':
      return 'See the fixes in the planner';
    case 'plan':
      return 'Open plan';
    case 'weigh_spool':
      return `Weigh ${item.name}`;
    case 'print_to_confirm':
      return 'Confirm the print';
    case 'printer':
      return 'Open printer';
    case 'revision':
      return `Open ${item.name.replace(/^Revision /, 'revision ')}`;
    default:
      return `Open ${item.name}`;
  }
}
