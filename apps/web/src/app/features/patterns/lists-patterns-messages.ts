/** Boards P8.7 to P8.12 (notes, status, banner) and P10.1 to P10.7, with the archived line. */
import { Component } from '@angular/core';

import { Note } from '../../shared/ui/feedback/note';
import { PageBanner } from '../../shared/ui/feedback/page-banner';
import { ProblemBlock } from '../../shared/ui/feedback/problem-block';
import { Status } from '../../shared/ui/feedback/status';
import { TechnicalDetails } from '../../shared/ui/feedback/technical-details';
import { Icon } from '../../shared/ui/icon/icon';
import { PatternCell } from './lists-patterns-cell';

@Component({
  selector: 'app-lists-patterns-messages',
  imports: [Icon, Note, PageBanner, PatternCell, ProblemBlock, Status, TechnicalDetails],
  templateUrl: './lists-patterns-messages.html',
  host: { class: 'col g32' },
})
export class ListsPatternsMessages {
  protected readonly facts = {
    when: 'Thu 15 Jan, 18:16:04',
    what: 'Loading the library',
    answer: '503, database not ready',
    reference: '7f3a-21c9',
  };
}
