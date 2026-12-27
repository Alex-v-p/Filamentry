/** The page of one model (D2, boards A6, A7, A10): its sections in their fixed order. */
import { Component, inject } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Connection } from '../../../core/shell/connection';
import { Note, ProblemBlock } from '../../../shared/ui/feedback';
import { Button } from '../../../shared/ui/button/button';
import { Icon } from '../../../shared/ui/icon/icon';
import { ModelBuilds } from '../builds/model-builds';
import { ModelStore } from '../data/model-store';
import { DetailsList } from '../details/details-list';
import { ModelTexts } from '../details/model-texts';
import { ModelFiles } from '../files/model-files';
import { HistorySection } from '../history/history-section';
import { ModelParts } from '../parts/model-parts';
import { PlatesBlock } from '../plates/plates-block';
import { RevisionList } from '../revisions/revision-list';
import { SourceLinks } from '../sources/source-links';
import { TagSection } from '../tags/tag-section';
import { ModelActions } from './model-actions';
import { ModelHeader } from './model-header';
import { ModelViewer } from './model-viewer';

@Component({
  selector: 'app-model-page',
  imports: [
    Button,
    DetailsList,
    HistorySection,
    Icon,
    ModelBuilds,
    ModelFiles,
    ModelHeader,
    ModelParts,
    ModelTexts,
    ModelViewer,
    Note,
    PlatesBlock,
    ProblemBlock,
    RevisionList,
    RouterLink,
    SourceLinks,
    TagSection,
  ],
  providers: [ModelActions],
  templateUrl: './model-page.html',
})
export class ModelPage {
  protected readonly store = inject(ModelStore);

  protected readonly connection = inject(Connection);

  private readonly actions = inject(ModelActions);

  protected putBack(origin: EventTarget | null): void {
    const model = this.store.data()!.model;

    this.actions.archive(model, false, origin as HTMLElement);
  }
}
