/** The owner's answers to the two questions about a print. Each belongs to the print it was about. */
import { NOTHING_SEEN, type WeighForm } from './weigh-form';
import type { WeighQuestionState } from './weigh-question';
import type { WeighPreview, WeighedWhen } from './weigh-types';
import type { Choices } from './weigh-view-types';

export function createAnswers(question: WeighQuestionState, form: () => WeighForm | null) {
  return {
    /** Keeps what the server asks now, and lets go of answers about another print. */
    follow(preview: WeighPreview): void {
      const before = question.shown();
      question.remember(preview);

      const outdated = question.outdated();
      const fields = form()!.fields;
      const answer = fields.when().value();
      const { running, entered } = question.shown();

      // The scale was read before the refresh. Losing the print cannot make its timing known.
      if (!answer && before.running && !running && before.entered?.weight === entered?.weight) {
        fields.when().value.set({ attemptId: before.running.attempt_id, value: 'not_sure' });
      } else if (answer && !running && preview.not_counted === 'order_unknown') {
        if (answer.value !== 'not_sure') {
          fields.when().value.set({ ...answer, value: 'not_sure' });
        }
      } else if (outdated.when) {
        fields.when().value.set(null);
      }

      if (outdated.useForPrint) {
        fields.useForPrint().value.set(null);
      }
    },

    choose(kind: Choices['kind'], value: string): void {
      const fields = form()!.fields;
      const { running, measured } = question.shown();

      if (kind === 'when' && running) {
        const answer = { attemptId: running.attempt_id, value: value as WeighedWhen };

        fields.when().value.set(answer);
      } else if (kind === 'use' && measured) {
        const answer = { attemptId: measured.attempt_id, value: value === 'yes' };

        fields.useForPrint().value.set(answer);
      }
    },

    isChosen(kind: Choices['kind'], value: string): boolean {
      if (kind === 'when') {
        return (question.when() ?? 'not_sure') === value;
      }

      return question.useForPrint() === (value === 'yes');
    },

    forget(): void {
      const fields = form()!.fields;

      question.forget();
      fields.seen().value.set(NOTHING_SEEN);
      fields.when().value.set(null);
      fields.useForPrint().value.set(null);
      fields.isHeavierRight().value.set(false);
    },
  };
}
