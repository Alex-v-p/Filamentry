import type { ImportDraft, ModelDetail, Question } from '../data/import-types';

/**
 * The "which part" question with every part of the model to choose from, under the part's own name.
 * The API only sends what it guessed for each shape; those stay first in the list.
 */
export function withAllParts(question: Question, model: ModelDetail | null): Question {
  if (!model) {
    return question;
  }

  const choices = model.parts.map((part) => ({
    kind: 'whole_model' as const,
    model_id: model.id,
    model_name: model.name,
    is_archived: false,
    is_demo: model.is_demo,
    part_id: part.id,
    part_name: part.name ?? model.name,
    revision_id: null,
    revision_label: null,
    plate_id: null,
    plate_number: null,
    plate_name: null,
    match: 'close' as const,
    reasons: [],
  }));

  return { ...question, choices };
}

/** The name of a part that two changed shapes were given; the API refuses that. */
export function partChosenTwice(
  question: Question | undefined,
  answers: ImportDraft['shapes'] | undefined,
  model: ModelDetail | null,
): string | null {
  const chosen = (question?.shapes ?? []).flatMap((shape) => {
    const answer =
      answers?.find((one) => one.object_keys[0] === shape.object_keys[0]) ?? shape.answer;

    // A shape the part has already is no second revision of it.
    return answer?.role === 'part' && !shape.is_same_shape ? [answer.part_id] : [];
  });
  const twice = chosen.find((partId, at) => chosen.indexOf(partId) !== at);

  return twice ? (model?.parts.find((part) => part.id === twice)?.name ?? null) : null;
}
