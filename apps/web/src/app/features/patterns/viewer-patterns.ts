import { Component, inject, signal } from '@angular/core';

import { ThemeService } from '../../core/preferences/theme';
import { Viewport } from '../../core/shell/viewport';
import { Button } from '../../shared/ui/button/button';
import { Chip } from '../../shared/ui/button/chip';
import { Icon } from '../../shared/ui/icon/icon';
import { PreviewMeshSource } from '../../shared/viewer/preview-mesh-source';
import { AS_SAVED, ViewLayout } from '../../shared/viewer/viewer-types';
import { ComparePage } from '../models/compare/compare-page';
import type { CompareAction, CompareShown, Comparison } from '../models/compare/compare-types';
import { ModelView } from '../models/viewer/model-view';
import type { ViewAction, ViewShape } from '../models/viewer/view-source';
import {
  COMPARE_SCENES,
  REVISION_CHOICES,
  SyntheticMeshSource,
  VIEW_SCENES,
  ViewScene,
} from './viewer-patterns.data';

/** Every state of the 3D view and of Compare, with made-up shapes. Development only. */
@Component({
  selector: 'app-viewer-patterns',
  imports: [Button, Chip, ComparePage, Icon, ModelView],
  templateUrl: './viewer-patterns.html',
  providers: [{ provide: PreviewMeshSource, useClass: SyntheticMeshSource }],
})
export class ViewerPatterns {
  protected readonly theme = inject(ThemeService);

  protected readonly viewScenes = VIEW_SCENES;

  protected readonly compareScenes = COMPARE_SCENES;

  protected readonly revisions = REVISION_CHOICES;

  protected readonly viewActions: readonly ViewAction[] = [
    'download',
    'add_file',
    'check_again',
    'read_again',
    'use_mm',
    'use_inches',
  ];

  protected readonly compareActions: readonly CompareAction[] = ['print', 'use', 'set_unit'];

  protected readonly viewScene = signal<ViewScene | null>(VIEW_SCENES[0]);

  protected readonly compareScene = signal<(typeof COMPARE_SCENES)[number] | null>(null);

  /** After "Swap", in place of the comparison of the scene. */
  protected readonly compared = signal<Comparison | null>(null);

  protected readonly layout = signal<ViewLayout>(AS_SAVED);

  /** Object keys of the chosen part, on the page with parts. */
  protected readonly chosenPart = signal<readonly string[] | null>(null);

  protected readonly shown = signal<CompareShown>('side');

  protected readonly lastNote = signal('');

  private readonly isPhone = inject(Viewport).isPhone;

  protected height(): number {
    return this.isPhone() ? 330 : 640;
  }

  protected showView(scene: ViewScene): void {
    this.compareScene.set(null);
    this.viewScene.set(scene);
    this.layout.set(scene.layouts[0].layout);
    this.chosenPart.set(null);
  }

  protected choosePart(shape: ViewShape | null): void {
    this.chosenPart.set(shape?.objectKey ? [shape.objectKey] : null);
    this.note(`Shape: ${shape?.name ?? 'none'}`);
  }

  protected showCompare(scene: (typeof COMPARE_SCENES)[number]): void {
    this.viewScene.set(null);
    this.compared.set(null);
    this.compareScene.set(scene);
  }

  protected swap(original: Comparison): void {
    const { left, right, ...rest } = this.compared() ?? original;

    this.compared.set({ ...rest, left: right, right: left });
  }

  protected note(text: string): void {
    this.lastNote.set(text);
  }
}
