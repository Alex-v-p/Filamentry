import type { components } from '../../../core/api/generated/api';
import type { Surfaces } from '../../../shared/ui/surface';
import { ask } from '../../settings/ask-dialog';

/** The AI settings page and the AI summary use the same questions (D8 E27 and D9 F23). */
export function askToTurnAiOff(
  surfaces: Surfaces,
  source: components['schemas']['DetectionSource'] | null | undefined,
): Promise<boolean> {
  const effects =
    source === 'own'
      ? 'Written answers, suggested tags by AI, search by meaning and camera detection stop. ' +
        'The print running now is not checked further.'
      : 'Written answers, suggested tags by AI and search by meaning stop.';

  return ask(surfaces, {
    title: 'Turn AI off?',
    paragraphs: [
      `${effects} Tags and descriptions you accepted stay.`,
      'Running and waiting AI jobs will be cancelled.',
    ],
    stay: 'Keep AI on',
    go: 'Turn AI off',
  });
}

export function askToAcceptAiTags(surfaces: Surfaces): Promise<boolean> {
  return ask(surfaces, {
    title: 'Accept AI tags by themselves?',
    paragraphs: [
      'New tags from AI are added at once. Each one is marked as AI and can be undone.',
      'Waiting tags still need an answer. Tags you typed or locked stay as they are.',
    ],
    stay: 'Keep asking me',
    go: 'Accept them',
  });
}
