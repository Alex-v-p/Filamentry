import { type StopPreview, stopQuestion, stoppedMessage } from './stop-words';

const preview = (changes: Partial<StopPreview> = {}): StopPreview => ({
  version: 1,
  prints_freed: 0,
  freed_g: '0',
  kept_g: '0',
  kept: [],
  has_prints: false,
  ...changes,
});

const stopped = (freed: string, kept: string) => ({
  version: 2,
  freed_g: freed,
  kept_g: kept,
  can_undo: false,
});

describe('stopQuestion', () => {
  it('says that nothing is printed yet', () => {
    expect(stopQuestion(preview())).toBe(
      'Nothing is printed yet. The model stays in your library, and you can open the project again.',
    );
  });

  it('says what comes free and what stays reserved', () => {
    const running = preview({
      prints_freed: 6,
      freed_g: '602',
      kept_g: '363',
      kept: [
        { plate_name: 'Frame', is_printing: false },
        { plate_name: 'First rail pair', is_printing: true },
      ],
      has_prints: true,
    });

    expect(stopQuestion(running)).toBe(
      '602 g for six plates that haven’t started becomes free. 363 g stays reserved for Frame and ' +
        'First rail pair until you confirm them with their grams. Finished pieces and history ' +
        'stay, and you can open the project again.',
    );
  });

  it('says that a print goes on when nothing is reserved for it', () => {
    const kept = [
      { plate_name: 'Frame', is_printing: false },
      { plate_name: 'Lower panel', is_printing: true },
    ];

    expect(stopQuestion(preview({ kept, has_prints: true }))).toBe(
      'Lower panel goes on printing. Frame stays in “Prints to confirm”. Finished pieces and ' +
        'history stay, and you can open the project again.',
    );
  });
});

describe('stoppedMessage', () => {
  it('names only the amounts there are', () => {
    expect(stoppedMessage('Fan guard', stopped('0', '0'))).toBe('Fan guard stopped');
    expect(stoppedMessage('Fan guard', null)).toBe('Fan guard stopped');
    expect(stoppedMessage('Split Ethernet sleeve', stopped('17', '0'))).toBe(
      'Split Ethernet sleeve stopped, 17 g is free again',
    );
    expect(stoppedMessage('NAS enclosure', stopped('602', '363'))).toBe(
      'NAS enclosure stopped, 602 g is free again. 363 g stays reserved',
    );
  });
});
