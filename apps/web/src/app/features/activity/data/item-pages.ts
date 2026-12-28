/** Where a name in an entry leads. */
import { BUILT_PAGES } from '../../../core/shell/built-pages';
import { importLinks } from '../../add/data/import-links';
import { libraryLinks } from '../../library/data/library-links';
import { filamentLinks } from '../../filament/data/filament-links';
import { printerLinks } from '../../printer/printer-links';

/**
 * Null: there is no page for this kind, such as a part, whose page needs the model too; its name is
 * then plain.
 */
export function itemPage(kind: string, id: string): string | null {
  switch (kind) {
    case 'model':
      return libraryLinks.model(id);
    case 'collection':
      return libraryLinks.collection(id);
    case 'tag':
      return libraryLinks.tagsAndNames;
    case 'spool':
      return filamentLinks.spool(id);
    case 'attempt':
      return printerLinks.print(id);
    case 'alert':
      return `${printerLinks.alerts}/${id}`;
    case 'ai_run':
      return BUILT_PAGES.aiRuns ? `/ai/runs/${id}` : null;
    case 'folder':
      return `/folders/${id}`;
    case 'import':
      return importLinks.review(id);
    case 'plan':
    case 'planned_run':
    case 'plate':
      return '/planner';
    default:
      return null;
  }
}
