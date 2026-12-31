import { aiLinks, answerLink } from '../../../core/ai/ai-links';
import type { components } from '../../../core/api/generated/api';
import { alertLinks } from '../../alerts/data/alert-links';

type RunDetails = components['schemas']['RunDetails'];

export const settingsLinks = {
  page: '/settings/ai',
  limits: '/settings/ai?limits=1',
  settings: '/settings',
  activity: '/activity',
  runActivity: (id: string) => `/activity?item=${encodeURIComponent(id)}`,
  trial: alertLinks.trial,
  print: aiLinks.print,
};

export function resultLink(run: RunDetails): string | null {
  switch (run.result) {
    case 'tags':
      return aiLinks.suggestedTags;
    case 'description':
      return run.subject?.kind === 'model' ? answerLink('model', run.subject.id) : null;
    default:
      return null;
  }
}
