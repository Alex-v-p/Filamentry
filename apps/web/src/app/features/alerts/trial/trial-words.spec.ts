import { example, medium, picture } from './trial-spec-data';
import { Mistake, alarms, countedWith, detectionSaid, found, trialWords } from './trial-words';
import { savedImportWords, skippedWords } from './trial-upload';

describe('what a trial number may claim', () => {
  const withModel = {
    ...example.result!,
    run: { ...example.result!.run, sample: false, model_version: 'Synthetic picture model' },
  };

  it('attributes the example to the sample and names no model', () => {
    const words = trialWords({ ...example, result: withModel });

    expect(words).toMatchObject({ where: 'In the example trial', example: true, model: null });
    expect(words.caution).toContain('Not on your printer');
    expect(trialWords({ ...example, is_example: false }).example).toBe(true);
  });

  it('names the model on a real run over drawn sample pictures', () => {
    const words = trialWords({ ...example, is_example: false, result: withModel });

    expect(words).toMatchObject({
      where: 'in the sample pictures',
      example: false,
      model: 'Synthetic picture model',
    });
    expect(words.caution).toContain('Not on your printer');
    expect(words.caution).toContain('show how the trial works');
  });

  it('reserves the own-pictures claim for the owner’s model and pictures', () => {
    const own = { ...example, kind: 'own' as const, is_example: false };

    expect(trialWords({ ...own, result: withModel }).where).toBe('in your own pictures');
    expect(trialWords(own).where).toBe('In the example trial');
  });

  it('displays checked, not checked and each excluded group apart', () => {
    const words = trialWords({
      ...example,
      counts: { ...example.counts, skipped: 2, left_out: 1, not_labelled: 3 },
    });

    expect(words).toMatchObject({
      checked: 'Checked 612 of 640 pictures',
      notChecked: 'Not checked 28',
      skipped: 'Skipped 2',
      leftOut: 'Left out 1',
      notLabelled: 'Not labelled 3',
    });
  });

  it('uses the server estimate when supplied and leaves it out otherwise', () => {
    expect(trialWords(example).estimate).toBeNull();
    expect(trialWords({ ...example, expected_run_s: 840 }).estimate).toBe('About 14 min');
  });

  it('names exactly the pictures that would go, and only the result for sample pictures', () => {
    expect(trialWords(example).deleteTitle).toBe('Delete the result of the sample trial?');
    expect(
      trialWords({
        ...example,
        kind: 'own',
        is_example: false,
        result: withModel,
        counts: { ...example.counts, pictures: 124 },
      }).deleteTitle,
    ).toBe('Delete the trial and 124 pictures?');
  });
});

describe('trial figures and exclusions', () => {
  it('distinguishes no measurement from none of the measured failures', () => {
    expect(found(null, 0)).toBe('No failure in these pictures');
    expect(found(0, 12)).toBe('None of 12');
    expect(found(null, 12)).toBe('Unknown');
    expect(alarms({ ...medium, false_alarms: 0 })).toBe('None in 4 h 30 min');
    expect(alarms(medium)).toBe('2 in 4 h 30 min, about 0.4 an hour');
    expect(alarms({ ...medium, false_alarms_per_hour: 0.04 })).toContain('less than 0.1 an hour');
    expect(countedWith(30)).toBe('Counted with 2 pictures in a row, as set now.');
  });

  it('preserves recorded false alarms when an hourly rate cannot be measured', () => {
    const noCheckedFine = { ...medium, fine_s: 0, false_alarms_per_hour: null };
    const hourly =
      'Hourly rate unavailable because no pictures labelled “Nothing wrong” were checked.';

    expect(alarms(noCheckedFine)).toBe(`2 false alarms. ${hourly}`);
    expect(alarms({ ...noCheckedFine, false_alarms: null })).toBe(
      `False alarm count unavailable. ${hourly}`,
    );
  });

  it('reports all outcomes of a partial saved-print import', () => {
    expect(
      savedImportWords({
        added: 2,
        already_there: 1,
        picture_ids: ['first', 'second'],
        skipped: [
          { count: 1, reason: 'too_large' },
          { count: 2, reason: 'same_second' },
        ],
      }),
    ).toBe(
      '2 pictures added, 1 already there, 3 skipped. 1 is larger than 10 MB. ' +
        '2 have the same time as another picture.',
    );

    expect(
      savedImportWords({
        added: 0,
        already_there: 0,
        picture_ids: [],
        skipped: [{ count: 1, reason: 'no_longer_kept' }],
      }),
    ).toBe('0 pictures added, 0 already there, 1 skipped. 1 is no longer kept.');
  });

  it('explains how shorter and longer gaps affect the reported rate', () => {
    const own = { ...example, kind: 'own' as const, is_example: false, result: null };

    expect(trialWords({ ...own, usual_gap_s: 10 }).warning).toContain('higher');
    expect(trialWords({ ...own, usual_gap_s: 60 }).warning).toContain('lower');
    expect(trialWords({ ...own, usual_gap_s: 30 }).warning).toBeNull();
  });

  it('names skipped files by reason and shows at most two names', () => {
    expect(skippedWords({ reason: 'demo_picture', names: ['one.jpg'] })).toBe(
      '1 is a demo picture, not from your printer (one.jpg)',
    );
    expect(
      skippedWords({ reason: 'same_second', names: ['one.jpg', 'two.jpg', 'three.jpg'] }),
    ).toBe('3 have the same time as another picture (one.jpg, two.jpg and 1 more)');
  });

  it('keeps wholly unchecked, partly checked and fully checked mistakes distinct', () => {
    const row: Mistake = {
      kind: 'loose_strands',
      sort: 'missed',
      pictures: [picture('a', 0), picture('b', 1)],
      labels: ['loose_strands'],
      explanation: null,
      said: 'nothing_checked',
      said_kind: null,
      said_in: null,
      not_checked: 2,
      not_checked_reason: 'model_timeout',
    };

    expect(detectionSaid(row)).toBe('Not checked, the model answered too late.');
    expect(detectionSaid({ ...row, said: 'partly_checked', not_checked: 1, said_in: 1 })).toBe(
      'Detection said: nothing wrong in 1 picture, 1 wasn’t checked.',
    );
    expect(detectionSaid({ ...row, said: 'too_short', not_checked: 1, said_in: 1 })).toBe(
      'Seen in 1 of 2 pictures, too short for an alert. 1 wasn’t checked.',
    );
    expect(detectionSaid({ ...row, said: 'nothing_wrong', not_checked: 0 })).toBe(
      'Detection said: nothing wrong.',
    );
  });
});
