import type { InboxView } from '../data/inbox-address';
import { countLine, kindChip, whenChip } from './filter-words';

const view = (changes: Partial<InboxView> = {}): InboxView => ({
  look: false,
  kind: [],
  when: 'today',
  from: '',
  to: '',
  q: '',
  page: 1,
  ...changes,
});

describe('the words of the filters', () => {
  it('names up to two kinds', () => {
    expect(kindChip(view({ kind: ['printer_failure', 'camera'] }))).toBe('Kind: failure, camera');
    expect(kindChip(view({ kind: ['printer_failure', 'camera', 'ended'] }))).toBe('Kind: 3 chosen');
  });

  it('says which period the count is about', () => {
    expect(countLine(view({ when: '30d' }), 3, 11)).toBe('3 of 11 alerts from the last 30 days');
    expect(countLine(view({ when: 'all' }), 3, 11)).toBe('3 of 11 alerts');
    expect(whenChip(view({ from: '2026-01-01', to: '2026-01-14' }))).toBe(
      '1 Jan 2026 to 14 Jan 2026',
    );
  });
});
