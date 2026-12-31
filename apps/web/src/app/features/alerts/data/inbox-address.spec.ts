import { InboxView, inboxQuery, isNormalView, kindsFilter, periodOf } from './inbox-address';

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

describe('the address of the inbox', () => {
  it('reads several kinds joined with commas and ignores an unknown word', () => {
    expect(kindsFilter().read(['camera,nonsense,failed'])).toEqual(['printer_failure', 'camera']);
    expect(kindsFilter().write(['camera', 'printer_failure'])).toEqual(['failed,camera']);
    expect(kindsFilter().write([])).toEqual([]);
  });

  it('keeps the normal view for "To look at" and for one typed letter', () => {
    expect(isNormalView(view({ look: true, q: 'a' }))).toBe(true);
    expect(isNormalView(view({ kind: ['camera'] }))).toBe(false);
  });

  it('searches all dates from Today and keeps a chosen period', () => {
    expect(periodOf(view({ q: 'lid' }))).toBe('all');
    expect(periodOf(view({ q: 'lid', when: '7d' }))).toBe('7d');
  });

  it('leaves out what narrows nothing', () => {
    expect(inboxQuery(view(), 24, 0)).toEqual({
      kind: undefined,
      when: 'today',
      from: undefined,
      to: undefined,
      to_look_at: undefined,
      q: undefined,
      limit: 24,
      offset: 0,
    });
  });
});
