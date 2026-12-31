/** One project on "What to print": its deadline, totals and plates. */
import {
  Component,
  ElementRef,
  computed,
  inject,
  input,
  linkedSignal,
  output,
  signal,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import type { components } from '../../../core/api/generated/api';
import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { SegmentedField } from '../../../shared/ui/forms';
import { DemoMark } from '../../../shared/ui/numbers/demo-mark';
import { formatWhen } from '../../../shared/ui/numbers/times';
import { plannerLinks } from '../data/planner-links';
import { type Deadline, DeadlinePicker } from '../pickers/deadline-picker';
import { PlannerClock } from '../rules/planner-clock';
import { DraftActions } from './draft-actions';
import { PlateRow } from './plate-row';
import { totalsText } from './plate-words';

type EditProject = components['schemas']['EditProjectView'];

@Component({
  selector: 'app-edit-project',
  imports: [Button, DeadlinePicker, DemoMark, PlateRow, RouterLink, SegmentedField],
  host: { class: 'col g12' },
  templateUrl: './project-section.html',
})
export class ProjectSection {
  private readonly draft = inject(DraftActions);

  private readonly clock = inject(PlannerClock);

  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef);

  protected readonly connection = inject(Connection);

  readonly project = input.required<EditProject>();

  readonly partsAsked = output<EditProject>();

  protected readonly pickingDeadline = signal(false);

  protected readonly name = computed(() => this.project().name ?? 'Unknown model');

  protected readonly modelLink = computed(() => plannerLinks.model(this.project().model_id));

  protected readonly colours = computed(() =>
    this.project()
      .colours.map(
        (colour) =>
          `${colour.colour_name ?? 'Unknown colour'} · ${colour.plates} ${colour.plates === 1 ? 'plate' : 'plates'}`,
      )
      .join(', '),
  );

  protected readonly plateCount = computed(() => {
    const { plates } = this.project();
    const optional = plates.filter((plate) => plate.is_optional).length;
    const total = `${plates.length} ${plates.length === 1 ? 'plate' : 'plates'}`;

    return optional ? `${total}, ${optional} optional` : total;
  });

  protected readonly needed = computed(() => totalsText(this.project().needed));

  protected readonly withOptional = computed(() => {
    const totals = this.project().with_optional;

    return totals ? totalsText(totals) : null;
  });

  protected readonly deadline = computed<Deadline | null>(() => {
    const { deadline_at, when_late } = this.project();

    return deadline_at
      ? { at: deadline_at, whenLate: when_late === 'do_not_plan' ? 'tell' : 'plan_anyway' }
      : null;
  });

  protected readonly deadlineText = computed(() => {
    const { deadline_at } = this.project();

    if (deadline_at === null) {
      return 'no deadline';
    }

    const when = formatWhen(deadline_at, this.clock.now(), { style: 'moment', withTime: true });

    return when?.text ?? 'Unknown';
  });

  protected readonly lateChoices = [
    { value: 'plan_anyway', text: 'Plan it anyway' },
    { value: 'do_not_plan', text: 'Tell me, don’t plan' },
  ];

  private readonly storedWhenLate = computed(() => this.project().when_late ?? 'plan_anyway');

  /** What the control shows: the click at once, the stored value again after a refusal. */
  protected readonly whenLateShown = linkedSignal<string>(() => this.storedWhenLate());

  /** For `?project=`. */
  focusTitle(): void {
    const title = this.element.nativeElement.querySelector<HTMLElement>('h2');

    title?.scrollIntoView?.({ block: 'start' });
    title?.focus();
  }

  protected setDeadline(deadline: Deadline | null): void {
    this.pickingDeadline.set(false);
    this.save(deadline?.at ?? null, deadline?.whenLate === 'tell' ? 'do_not_plan' : 'plan_anyway');
  }

  protected setWhenLate(value: string | null): void {
    if (value === 'plan_anyway' || value === 'do_not_plan') {
      this.whenLateShown.set(value);
      this.save(this.project().deadline_at, value);
    }
  }

  private save(at: string | null, whenLate: 'plan_anyway' | 'do_not_plan'): void {
    this.draft.change(
      {
        kind: 'deadline',
        project_id: this.project().project_id,
        deadline_at: at,
        when_late: whenLate,
      },
      `the deadline of ${this.name()}`,
      undefined,
      () => this.whenLateShown.set(this.storedWhenLate()),
    );
  }
}
