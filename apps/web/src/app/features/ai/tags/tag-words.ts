import type { components } from '../../../core/api/generated/api';
import { valueWords } from '../ask/answer-words';

type Schema = components['schemas'];

export type SuggestedTag = Schema['TagSuggestionOut'];
export type TagDecision = Schema['TagDecisionRequest'];
export type DecisionResult = Schema['TagDecisionResult'];
export type ModelSuggestions = Schema['ModelSuggestions'];
export type SuggestionView = Schema['SuggestionView'];

export const TAG_VIEWS = {
  review: 'To review',
  ai: 'From AI',
  rules: 'From rules',
  rejected: 'Rejected',
  added: 'Added by AI',
} satisfies Record<SuggestionView, string>;

const CHANGED_SINCE = {
  name: 'You changed its name since',
  notes: 'You changed its notes since',
  other_names: 'You changed its other names since',
  revision: 'Its revision changed since',
  tags: 'You changed the tags since',
  filament_or_plan: 'Its filament or plan changed since',
  prints: 'Its prints changed since',
} satisfies Record<Schema['ChangedSince'], string>;

export function changedWords(reason: Schema['ChangedSince']): string {
  return CHANGED_SINCE[reason];
}

export function evidenceText(parts: SuggestedTag['reason']): string {
  return parts
    .map((part) => {
      switch (part.type) {
        case 'text':
          return part.text;
        case 'value':
          return valueWords(part);
        case 'link':
          return part.name;
      }
    })
    .join('');
}

export function decisionError(code: string | null): string {
  switch (code) {
    case 'already_accepted':
      return 'Already accepted on another device';
    case 'already_rejected':
      return 'Already rejected on another device';
    case 'suggestion_changed':
    case 'changed_since_suggested':
      return 'This suggestion changed. Nothing was saved.';
    default:
      return 'Couldn’t save this decision.';
  }
}

export function alreadyDecided(code: string | null): boolean {
  return code === 'already_accepted' || code === 'already_rejected';
}

export function canUndo(result: DecisionResult, decision: TagDecision['decision']): boolean {
  return (
    result.error_code === null &&
    result.suggestion !== null &&
    result.suggestion.existing_tag === null &&
    (decision === 'accept' || decision === 'change' || decision === 'reject')
  );
}

export function editedTagDecision(tag: SuggestedTag, word: string): TagDecision {
  const name = word.trim();

  return name === tag.tag
    ? { suggestion_id: tag.id, decision: 'accept' }
    : { suggestion_id: tag.id, decision: 'change', tag: name };
}

export function tagError(word: string): string | null {
  const size = [...word.trim()].length;

  if (size === 0) {
    return 'Enter a tag.';
  }

  return size > 40 ? 'Enter up to 40 characters.' : null;
}

export function decisionText(result: DecisionResult, decision: TagDecision): string {
  if (result.message) {
    return result.message;
  }

  const tag = result.suggestion;
  switch (decision.decision) {
    case 'accept':
    case 'change':
      return `You accepted “${tag?.changed_to ?? tag?.tag ?? decision.tag}”`;
    case 'reject':
      return `You rejected “${tag?.tag}”`;
    case 'drop':
      return 'Suggestion dropped';
    case 'undo':
      return 'Undone';
  }
}

export function holdNewSuggestions(models: ModelSuggestions[], seen: ReadonlySet<string>) {
  return models.flatMap((model) => {
    const suggestions = model.suggestions.filter((tag) => seen.has(tag.id));

    return suggestions.length ? [{ ...model, suggestions }] : [];
  });
}
