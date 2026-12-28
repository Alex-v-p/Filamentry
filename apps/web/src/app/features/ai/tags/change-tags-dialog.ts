import { Component, computed, signal } from '@angular/core';

import { Button } from '../../../shared/ui/button/button';
import {
  SurfaceFrame,
  SurfaceMain,
  SurfaceOther,
  Surfaces,
  injectSurface,
} from '../../../shared/ui/surface';
import { SuggestionTarget } from './suggestion-target';
import { TagDecision, tagError } from './tag-words';

export const CHANGE_LIMIT = 20;

@Component({
  selector: 'app-change-tags-dialog',
  imports: [Button, SurfaceFrame, SurfaceMain, SurfaceOther],
  templateUrl: './change-tags-dialog.html',
})
class ChangeTagsDialog {
  protected readonly surface = injectSurface<SuggestionTarget[], TagDecision[]>();
  protected readonly targets = this.surface.data;
  protected readonly words = signal(this.targets.map(({ tag }) => tag.tag));
  protected readonly same = signal(false);
  protected readonly oneWord = signal('');
  protected readonly submitted = signal(false);
  protected readonly tagError = tagError;

  protected readonly unsaved = computed(() =>
    this.same() || this.words().some((word, index) => word !== this.targets[index].tag.tag)
      ? 'Your changes to the tags aren’t saved.'
      : null,
  );

  protected change(index: number, word: string): void {
    this.words.update((words) => words.map((value, one) => (one === index ? word : value)));
  }

  protected save(event: Event): void {
    event.preventDefault();
    this.submitted.set(true);
    const words = this.same() ? this.targets.map(() => this.oneWord()) : this.words();

    if (words.some(tagError)) {
      return;
    }

    this.surface.close(
      this.targets.map(({ tag }, index): TagDecision => ({
        suggestion_id: tag.id,
        decision: words[index].trim() === tag.tag ? 'accept' : 'change',
        tag: words[index].trim(),
      })),
    );
  }
}

export function changeTags(surfaces: Surfaces, targets: SuggestionTarget[], origin: HTMLElement) {
  return surfaces.open<ChangeTagsDialog, SuggestionTarget[], TagDecision[]>(ChangeTagsDialog, {
    kind: 'dialog',
    title: `Change ${targets.length} tags`,
    origin,
    data: targets,
  }).closed;
}
