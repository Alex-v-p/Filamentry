import { Component, computed, inject, input, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';

import { answerLink } from '../../../core/ai/ai-links';
import type { Question } from '../../../core/ai/ask';
import type { components } from '../../../core/api/generated/api';
import { formatTime } from '../../../core/format/instant';
import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import { AnswerLine } from './answer-line';
import { valueWords } from './answer-words';

type Answer = components['schemas']['WrittenAnswer'];

@Component({
  selector: 'app-written-answer',
  imports: [AnswerLine, Button, Icon, RouterLink],
  templateUrl: './written-answer.html',
  host: { class: 'col g16' },
})
export class WrittenAnswer {
  readonly answer = input.required<Answer>();

  readonly question = input.required<Question>();

  private readonly router = inject(Router);

  protected readonly expanded = signal(false);

  protected readonly sources = computed(() => {
    const sources = this.answer().sources;
    const shown = this.expanded() ? sources : sources.slice(0, 6);

    return shown.map((source) => {
      const link = answerLink(source.kind, source.id, this.question().subject);

      return { ...source, link: link ? this.router.parseUrl(link) : null };
    });
  });

  protected readonly amount = (value: components['schemas']['AnswerValue'] | null) =>
    value ? valueWords(value) : 'Not known';

  protected readonly formatTime = formatTime;
}
