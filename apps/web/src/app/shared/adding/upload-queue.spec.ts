import { Subject } from 'rxjs';

import { ApiProblem } from '../../core/api/problem';
import { SendEvent, Upload, UploadQueue } from './upload-queue';

function setUp() {
  const sent: { upload: Upload; answer: Subject<SendEvent<string>> }[] = [];
  const queue = new UploadQueue<string>((upload) => {
    const answer = new Subject<SendEvent<string>>();

    sent.push({ upload, answer });

    return answer;
  });

  return { queue, sent };
}

const file = (name: string) => new File(['solid'], name);

const lost = () =>
  new ApiProblem({ kind: 'unreachable', status: 0, code: 'unreachable', detail: 'No answer.' });

const states = (queue: UploadQueue<string>) => queue.items().map((item) => item.state);

afterEach(() => vi.useRealTimers());

describe('UploadQueue', () => {
  it('sends one file at a time in drop order, with one drop for all', () => {
    const { queue, sent } = setUp();

    queue.add([file('a.stl'), file('b.stl')]);
    expect(states(queue)).toEqual(['uploading', 'waiting']);

    sent[0].answer.next({ kind: 'done', result: 'first' });
    expect(states(queue)).toEqual(['done', 'uploading']);
    expect(sent[1].upload.dropId).toBe(sent[0].upload.dropId);
    expect(sent[1].upload.key).not.toBe(sent[0].upload.key);
  });

  it('tries again after a lost connection with the same key, and then stops', () => {
    vi.useFakeTimers();

    const { queue, sent } = setUp();

    queue.add([file('a.stl')]);

    for (const wait of [5, 10, 20, 40, 60]) {
      sent.at(-1)!.answer.error(lost());
      expect(queue.items()[0].retryInSeconds).toBe(wait);
      vi.advanceTimersByTime(wait * 1000);
    }

    sent.at(-1)!.answer.error(lost());
    expect(states(queue)).toEqual(['stopped']);
    expect(new Set(sent.map((one) => one.upload.key)).size).toBe(1);
  });

  it('keeps a refused file in the list with its reason and goes on', () => {
    const { queue, sent } = setUp();

    queue.add([file('a.stl'), file('b.stl')]);
    sent[0].answer.error(
      new ApiProblem({ kind: 'problem', status: 413, code: 'too_large', detail: 'Too big.' }),
    );

    expect(states(queue)).toEqual(['stopped', 'uploading']);
    expect(queue.items()[0].problem?.detail).toBe('Too big.');
  });

  it.each([1, 101, 300])('drains %i files without another tap', (count) => {
    const { queue, sent } = setUp();

    queue.add(Array.from({ length: count }, (_, index) => file(`${index}.stl`)));
    for (let index = 0; index < count; index++) {
      expect(sent[index].upload.file.name).toBe(`${index}.stl`);
      expect(sent[index].upload.dropId).toBe(sent[0].upload.dropId);
      expect(sent[index].upload.expectedCount).toBe(count);
      sent[index].answer.next({ kind: 'done', result: 'saved' });
    }

    expect(queue.items()).toHaveLength(count);
    expect(queue.isSending()).toBe(false);
  });

  it('keeps the first 101 members together when a second drop arrives', () => {
    const { queue, sent } = setUp();

    queue.add(Array.from({ length: 101 }, (_, index) => file(`${index}.stl`)));
    queue.add([file('second.stl')]);
    for (let index = 0; index < 101; index++) {
      expect(sent[index].upload.dropId).toBe(sent[0].upload.dropId);
      sent[index].answer.next({ kind: 'done', result: 'saved' });
    }

    expect(sent[101].upload.dropId).not.toBe(sent[0].upload.dropId);
    expect(sent[101].upload.expectedCount).toBe(1);
  });

  it('stops a cancelled file and starts the next', () => {
    const { queue, sent } = setUp();

    queue.add([file('a.stl'), file('b.stl')]);
    queue.remove(queue.items()[0].id);

    expect(sent[0].answer.observed).toBe(false);
    expect(states(queue)).toEqual(['uploading']);
    expect(queue.isSending()).toBe(true);
  });
});
