import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  input,
  output,
  signal,
  viewChild,
} from '@angular/core';

import { Connection } from '../../../core/shell/connection';
import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import { SampleMark } from '../../../shared/ui/numbers';
import { Surfaces, openMenu, protectChanges } from '../../../shared/ui/surface';
import { TagActions } from './tag-actions';
import {
  SuggestedTag,
  TagDecision,
  changedWords,
  editedTagDecision,
  evidenceText,
  tagError,
} from './tag-words';

@Component({
  selector: 'app-suggestion-row',
  imports: [Button, Icon, SampleMark],
  templateUrl: './suggestion-row.html',
  host: { class: 'block min-w-0' },
})
export class SuggestionRow {
  readonly tag = input.required<SuggestedTag>();
  readonly error = input<string | null>(null);
  readonly canLookAgain = input(false);
  readonly onModel = input(false);

  readonly decided = output<TagDecision>();
  readonly lookAgain = output<HTMLElement>();

  protected readonly connection = inject(Connection);
  private readonly tags = inject(TagActions);
  private readonly surfaces = inject(Surfaces);
  private readonly injector = inject(Injector);

  protected readonly edited = signal<string | null>(null);
  protected readonly validation = signal<string | null>(null);
  protected readonly busy = computed(() => this.tags.busy(this.tag().id));
  protected readonly reason = computed(() => evidenceText(this.tag().reason));
  protected readonly changedWords = changedWords;

  private readonly field = viewChild<ElementRef<HTMLInputElement>>('word');
  private readonly changeButton = viewChild<ElementRef<HTMLButtonElement>>('changeButton');
  private readonly more = viewChild<ElementRef<HTMLButtonElement>>('more');

  constructor() {
    protectChanges(() => {
      const word = this.edited();

      return word !== null && word !== this.tag().tag && !this.busy()
        ? 'Your changes to the tag aren’t saved.'
        : null;
    });
  }

  protected menu(event: Event): void {
    const origin = event.currentTarget as HTMLElement;
    const unavailable = this.connection.isOffline() ? 'No connection.' : undefined;

    openMenu(this.surfaces, {
      title: `More for ${this.tag().tag}`,
      origin,
      entries: [
        { text: 'Change, then accept', unavailable, run: () => this.openField() },
        { text: 'Reject', unavailable, run: () => this.decide('reject') },
      ],
    });
  }

  protected openField(): void {
    this.edited.set(this.tag().tag);
    this.validation.set(null);
    afterNextRender(() => this.field()?.nativeElement.select(), { injector: this.injector });
  }

  protected cancel(event?: Event): void {
    event?.stopPropagation();
    event?.preventDefault();
    this.edited.set(null);
    afterNextRender(
      () => {
        const change = this.changeButton()?.nativeElement;
        const button = change?.offsetParent ? change : this.more()?.nativeElement;
        button?.focus();
      },
      { injector: this.injector },
    );
  }

  protected save(event: Event): void {
    event.preventDefault();

    if (this.busy() || this.connection.isOffline() || this.tag().changed_since) {
      return;
    }

    const word = this.edited()?.trim() ?? '';
    const error = tagError(word);
    this.validation.set(error);

    if (error) {
      this.field()?.nativeElement.focus();
      return;
    }

    this.decided.emit(editedTagDecision(this.tag(), word));
  }

  protected decide(decision: TagDecision['decision']): void {
    this.decided.emit({ decision, suggestion_id: this.tag().id });
  }

  protected again(event: Event): void {
    this.lookAgain.emit(event.currentTarget as HTMLElement);
  }
}
