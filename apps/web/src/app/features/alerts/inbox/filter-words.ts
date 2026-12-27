/** The words of the filter buttons and of the line above the filtered list (C9, C10). */
import { formatDate } from '../../../core/format/instant';
import { InboxView, periodOf } from '../data/inbox-address';
import { KIND_WORDS } from '../text/alert-text';

const PERIOD_WORDS = {
  today: 'Today',
  '7d': 'Last 7 days',
  '30d': 'Last 30 days',
  all: 'All dates',
};

/** "Kind: failure, camera"; from three, "Kind: 3 chosen". */
export function kindChip({ kind }: Pick<InboxView, 'kind'>): string {
  if (!kind.length) {
    return 'Kind';
  }

  return kind.length > 2
    ? `Kind: ${kind.length} chosen`
    : `Kind: ${kind.map((one) => KIND_WORDS[one].short).join(', ')}`;
}

function dayWords(day: string): string {
  return formatDate(`${day}T12:00:00Z`)!;
}

export function whenChip(view: InboxView): string {
  if (view.from || view.to) {
    const from = view.from ? dayWords(view.from) : 'the start';
    const to = view.to ? dayWords(view.to) : 'today';

    return `${from} to ${to}`;
  }

  return PERIOD_WORDS[periodOf(view)];
}

/** "3 of 11 alerts from the last 30 days" */
export function countLine(view: InboxView, total: number, ofPeriod: number): string {
  const count = `${total} of ${ofPeriod} alerts`;

  if (view.from || view.to) {
    return `${count} from ${whenChip(view)}`;
  }

  const period = periodOf(view);

  if (period === 'all') {
    return count;
  }

  return period === 'today'
    ? `${count} from today`
    : `${count} from the ${PERIOD_WORDS[period].toLowerCase()}`;
}
