import assert from 'node:assert/strict';
import {test} from 'node:test';
import {reconcileTrial} from '../scripts/muse-reconcile.mjs';

const a = 'sample-a', b = 'sample-b';
const digests = {[a]:'1'.repeat(64), [b]:'2'.repeat(64)};
const seen = {[a]:{digest:digests[a]}, [b]:{digest:digests[b]}};

function fixture(change = () => {}) {
  const event = (phase, sample, elapsed_ms, extra) =>
    ({phase, sample, elapsed_ms, backend:'isolated_core', ...extra});
  const entries = [
    event('discovery', undefined, 5),
    event('accepted', a, 10, {commit_ms:2}),
    event('accepted', b, 12, {commit_ms:1}),
    event('wait', b, 13),
    event('completed', b, 17, {digest:digests[b]}),
    event('offered', b, 18, {digest:digests[b]}),
    event('completed', a, 19, {digest:digests[a]}),
    event('read', a, 20),
    event('offered', a, 20, {digest:digests[a]}),
    event('wait', b, 21),
    {core:{pending:2, tasks:2, tool_calls:2, phone_requests:0, wrong_origin:2, unconfirmed:2,
      digests:{...digests}}}
  ];
  change(entries);
  return ['trial ready', ...entries.map(e => JSON.stringify(e)), 'trial stopped: sigterm', ''].join('\r\n');
}

test('match both reverse results independently without publishing identifiers or inferring receipt', () => {
  const result = reconcileTrial(fixture(), seen);
  assert.equal(result.displayed, 2);
  assert.equal(result.checked, 0);
  assert.equal(result.pending, 2);
  assert.deepEqual(result.samples[a], {commit_ms:2, accepted_to_offer_ms:10, completed_to_offer_ms:1,
    first_offer:'before_check', accepted_to_check_offer_ms:null, check_processing_ms:null,
    check_displayed:false, check_display_ms:null,
    displayed:true, display_ms:null, membership:null, extra_charge:null});
  assert.equal(result.samples[b].accepted_to_offer_ms, 6);
  assert.doesNotMatch(JSON.stringify(result), /[0-9a-f]{64}/);
});

test('manual checks need fresh matching evidence from the worker and the response', () => {
  const checks = {[b]:'3'.repeat(64), [a]:'4'.repeat(64)};
  const log = change => fixture(rows => {
    rows.at(-1).core.checks = {...checks};
    rows.splice(-1, 0, ...[b, a].flatMap((sample, index) => ['checked','check_offered'].map(phase =>
      ({phase, sample, elapsed_ms:22 + index, backend:'isolated_core', digest:checks[sample]}))));
    change?.(rows);
  });
  assert.equal(reconcileTrial(log()).checked, 2);
  assert.equal(reconcileTrial(log()).displayed, 0);
  assert.equal(reconcileTrial(log(), seen).checks_displayed, 0);
  assert.equal(reconcileTrial(log(), {[a]:{...seen[a], check_digest:checks[a]}}).checks_displayed, 1);
  assert.throws(() => reconcileTrial(log(), {[a]:{...seen[a], check_digest:checks[b]}}), /invalid observation/);
  assert.throws(() => reconcileTrial(fixture(), {[b]:{...seen[b], check_digest:checks[b]}}), /invalid observation/);
  const closed = log(rows => rows.splice(-1, 0, ...[a,b].map(sample => ({
    phase:'closed', sample, elapsed_ms:25, backend:'isolated_core'}))));
  assert.equal(reconcileTrial(closed).checked, 2);
  for (const change of [
    rows => { rows.at(-2).digest = checks[b]; },
    rows => { rows.at(-2).digest = rows.at(-1).core.checks[a] = digests[a]; },
    rows => { rows.splice(-3, 1); },
    rows => { delete rows.at(-1).core.checks; }
  ]) assert.throws(() => reconcileTrial(log(change)), /^Error: invalid trial$/);
});

test('a worker check without a response cannot count as a displayed check', () => {
  const check = '3'.repeat(64);
  const log = fixture(rows => {
    rows.at(-1).core.checks = {[a]:check};
    rows.splice(-1, 0, {phase:'checked', sample:a, elapsed_ms:22, backend:'isolated_core', digest:check});
  });
  assert.throws(() => reconcileTrial(log, {[a]:{...seen[a], check_digest:check}}), /^Error: invalid observation$/);
  const result = reconcileTrial(log, seen);
  assert.equal(result.checked, 1);
  assert.equal(result.checks_offered, 0);
  assert.equal(result.checks_displayed, 0);
  assert.equal(result.samples[a].accepted_to_check_offer_ms, null);
});

test('protocol closure may be fetched later and is not receipt or display evidence', () => {
  const check = '3'.repeat(64);
  const log = phases => fixture(rows => {
    rows.at(-1).core.checks = {[a]:check};
    rows.splice(-1, 0, ...phases.map((phase, n) => ({
      phase, sample:a, elapsed_ms:25 + n, backend:'isolated_core',
      ...(['checked','check_offered'].includes(phase) ? {digest:check} : {})
    })));
  });
  const done = ['check_started','checked','query_closed'];
  const late = [...done, 'read','check_offered','closure_offered','read'];
  const beforeRead = reconcileTrial(log(done));
  assert.equal(beforeRead.closed_after_check, 1);
  assert.equal(beforeRead.closures_offered, 0);
  const afterRead = reconcileTrial(log(late));
  assert.equal(afterRead.closures_offered, 1);
  assert.equal(afterRead.checks_displayed, 0);
  assert.equal(afterRead.pending, 2);
  for (const broken of [
    ['query_closed', 'checked'], [...done, 'closure_offered'],
    [...late, 'query_closed'], [...late, 'closure_offered'], [...late, 'closed'],
    ['checked','check_offered','closure_offered']
  ]) assert.throws(() => reconcileTrial(log(broken)), /invalid trial/);
});

test('same-millisecond fallback uses event order, not a guessed display time', () => {
  const check = '3'.repeat(64);
  const log = (change = () => {}) => fixture(rows => {
    rows.at(-1).core.checks = {[b]:check};
    rows.splice(3, 1);
    const event = {sample:b, elapsed_ms:18, backend:'isolated_core', digest:check};
    rows.splice(4, 0, {...event, phase:'checked'});
    rows.splice(6, 0, {...event, phase:'check_offered'});
    change(rows);
  });
  const observed = {...seen[b], check_digest:check};
  const result = reconcileTrial(log(), {[b]:{...observed, check_display_ms:8}});
  assert.equal(result.checks_offered, 1);
  assert.equal(result.checks_displayed, 1);
  assert.equal(result.samples[b].first_offer, 'after_check');
  assert.equal(result.samples[b].accepted_to_check_offer_ms, 6);
  assert.equal(result.samples[b].check_processing_ms, null);
  assert.equal(result.samples[b].check_display_ms, 8);
  assert.equal(result.samples[b].display_ms, null);
  assert.equal(result.samples[a].check_displayed, false);
  assert.equal(result.pending, 2);
  for (const observation of [{...observed, check_display_ms:5}, {...seen[b], check_display_ms:8}]) {
    assert.throws(() => reconcileTrial(log(), {[b]:observation}), /^Error: invalid observation$/);
  }
  assert.throws(() => reconcileTrial(log(rows => rows.splice(5, 0, rows.splice(6, 1)[0]))), /invalid trial/);
  assert.throws(() => reconcileTrial(log(rows => rows.splice(6, 0, rows[6]))), /invalid trial/);
});

test('query timing excludes human wait and deferred reads, preserving measured zero', () => {
  const check = '3'.repeat(64);
  const log = (duration, change = () => {}) => fixture(rows => {
    rows.at(-1).core.checks = {[a]:check};
    const event = {sample:a, backend:'isolated_core'};
    rows.splice(-1, 0,
      {...event, phase:'check_started', elapsed_ms:300000},
      {...event, phase:'checked', digest:check, elapsed_ms:300000 + duration},
      {...event, phase:'read', elapsed_ms:301000},
      {...event, phase:'check_offered', digest:check, elapsed_ms:301001});
    change(rows);
  });
  for (const ms of [0, 17]) {
    const result = reconcileTrial(log(ms), seen);
    assert.equal(result.samples[a].check_processing_ms, ms);
    assert.equal(result.samples[a].accepted_to_check_offer_ms, 300991);
    assert.equal(result.samples[a].check_displayed, false);
    assert.equal(result.samples[b].check_processing_ms, null);
  }
  for (const change of [
    rows => rows.splice(-5, 0, rows.at(-5)),
    rows => rows.splice(-4, 0, {...rows.at(-4), phase:'check_started'}),
    rows => { rows.at(-5).sample = b; },
    rows => rows.splice(-4, 2)
  ]) assert.throws(() => reconcileTrial(log(17, change)), /^Error: invalid trial$/);
});

function timedPair() {
  const checks = {[a]:'3'.repeat(64), [b]:'4'.repeat(64)};
  const log = fixture(rows => {
    rows.at(-1).core.checks = checks;
    for (const [sample, time] of [[b, 1000], [a, 2000]]) {
      rows.splice(-1, 0, ...['check_started','checked','check_offered'].map((phase, index) => ({
        phase, sample, elapsed_ms:time + index, backend:'isolated_core',
        ...(index ? {digest:checks[sample]} : {})
      })));
    }
  });
  const observed = {
    [a]:{...seen[a], check_digest:checks[a], marks:{copy:100, sent:108, auto:130, ask:2080, asked:2100, seen:2170}},
    [b]:{...seen[b], check_digest:checks[b], marks:{copy:105, sent:110, ask:1090, asked:1100, seen:1140}}
  };
  return {log, observed};
}

test('paired marks measure user-observed intervals separately from service times and ACKs', () => {
  const {log, observed} = timedPair();
  const result = reconcileTrial(log, observed);
  assert.deepEqual(result.operator, {reverse_lookup:true, reverse_marks:true, samples:{
    [a]:{before_lookup:true, first_seen_ms:22, lookup_seen_ms:70, until_lookup_ms:1992,
      submit_mark_gap_ms:8, lookup_mark_gap_ms:20},
    [b]:{before_lookup:false, first_seen_ms:1030, lookup_seen_ms:40, until_lookup_ms:990,
      submit_mark_gap_ms:5, lookup_mark_gap_ms:10}
  }});
  assert.equal(result.pending, 2);
  assert.equal(result.samples[a].display_ms, null);
  assert.equal(result.samples[b].check_display_ms, null);
  assert.equal(result.samples[a].check_processing_ms, 1);
  assert.doesNotMatch(JSON.stringify(result), /[0-9a-f]{64}/);
  assert.equal(reconcileTrial(log, seen).operator, undefined);
});

test('sample review needs the observed place, both matching codes and manual lookup timing', () => {
  const {log, observed} = timedPair();
  assert.equal(reconcileTrial(log, observed).timed_sample_lookups, 0);
  observed[a].place = '样例地点 A';
  assert.equal(reconcileTrial(log, observed).timed_sample_lookups, 1);
  observed[b].place = '样例地点 B';
  observed[a].submission_attempts = 2;
  const report = reconcileTrial(log, observed);
  assert.equal(report.timed_sample_lookups, 2);
  assert.equal(report.pending, 2);
  assert.equal(report.operator.samples[a].first_seen_ms, null);
  assert.equal(report.samples[a].display_ms, null);
  assert.doesNotMatch(JSON.stringify(report), /样例地点|[0-9a-f]{64}/);
  delete observed[a].marks;
  delete observed[a].submission_attempts;
  delete observed[b].marks;
  assert.equal(reconcileTrial(log, observed).timed_sample_lookups, 0);
});

test('sample review rejects mismatched places, mismatched checks and unrecognized inputs', () => {
  for (const change of [
    r => { r[b].place = r[a].place; },
    r => { r[a].place = 'unrelated'; },
    r => { r[b].place = null; },
    r => { r[a].check_digest = r[b].check_digest; },
    r => { delete r[b].check_digest; },
    r => { r[b].receipt = true; }
  ]) {
    const {log, observed} = timedPair();
    observed[a].place = '样例地点 A';
    observed[b].place = '样例地点 B';
    assert.equal(reconcileTrial(log, observed).timed_sample_lookups, 2);
    change(observed);
    assert.throws(() => reconcileTrial(log, observed), /^Error: invalid observation$/);
  }
});

test('operator send order is distinct from arrival order and ties are indeterminate', () => {
  const {log, observed} = timedPair();
  observed[a].marks.sent = 112;
  const {operator} = reconcileTrial(log, observed);
  assert.equal(operator.reverse_marks, false);
  assert.equal(operator.reverse_lookup, true);
  observed[a].marks.sent = observed[b].marks.sent;
  assert.equal(reconcileTrial(log, observed).operator.reverse_marks, null);
});

test('a repeated submission invalidates only the intervals and order tied to its first send', () => {
  const {log, observed} = timedPair();
  observed[a].submission_attempts = 2;
  const result = reconcileTrial(log, observed);
  assert.equal(result.operator.reverse_marks, null);
  assert.equal(result.operator.reverse_lookup, true);
  assert.equal(result.operator.samples[a].first_seen_ms, null);
  assert.equal(result.operator.samples[a].until_lookup_ms, null);
  assert.equal(result.operator.samples[a].submit_mark_gap_ms, null);
  assert.equal(result.operator.samples[a].lookup_seen_ms, 70);
  assert.equal(result.operator.samples[b].first_seen_ms, 1030);
  assert.equal(result.checks_displayed, 2);
  for (const invalid of [0, 1.1, '2', null]) {
    observed[a].submission_attempts = invalid;
    assert.throws(() => reconcileTrial(log, observed), /^Error: invalid observation$/);
  }
});

test('new reports gate B on A acceptance and A lookup on the B result', () => {
  const {log, observed} = timedPair();
  Object.assign(observed[a].marks, {sent:101, accepted:103});
  Object.assign(observed[b].marks, {copy:104, accepted:115});
  assert.equal(reconcileTrial(log, observed).operator.reverse_marks, true);
  observed[a].marks.accepted = 106;
  assert.throws(() => reconcileTrial(log, observed), /invalid observation/);
  observed[a].marks.accepted = 103;
  observed[b].marks.seen = 2081;
  assert.throws(() => reconcileTrial(log, observed), /invalid observation/);
  observed[b].marks.seen = 1140;
  delete observed[b].marks.accepted;
  assert.throws(() => reconcileTrial(log, observed), /invalid observation/);
});

test('paired marks reject missing codes, crossed rounds and impossible shared-clock windows', () => {
  const {log} = timedPair();
  for (const change of [
    r => { delete r[b].marks; },
    r => { delete r[b].check_digest; },
    r => { r[a].check_digest = r[b].check_digest; },
    r => { r[b].marks.asked = 1080; },
    r => { r[a].marks.auto = 107; },
    r => { r[b].marks.auto = 1091; },
    r => { r[a].marks.private = 'must not appear'; },
    r => { r[a].marks.seen = 1800001; },
    r => { r[b].marks.seen = NaN; },
    r => { r[b].marks.ask = '1090'; },
    r => { r[a].marks = null; },
    r => { r[a].marks.auto = 110; r[b].marks.ask = 1098; },
    r => { for (const key in r[b].marks) r[b].marks[key] += 500; }
  ]) {
    const {observed} = timedPair();
    change(observed);
    assert.throws(() => reconcileTrial(log, observed), /^Error: invalid observation$/);
  }
  const old = log.split('\n').filter(line => !line.includes('check_started')).join('\n');
  assert.throws(() => reconcileTrial(old, timedPair().observed), /^Error: invalid observation$/);
});

test('a read is not a display, measured zero is not missing, and one observation never credits its peer', () => {
  const result = reconcileTrial(fixture(), {[b]:{...seen[b], display_ms:11, membership:0, extra_charge:0}});
  assert.equal(result.displayed, 1);
  assert.equal(result.samples[a].displayed, false);
  assert.equal(result.samples[b].display_ms, 11);
  assert.equal(result.samples[b].membership, 0);
  assert.equal(result.samples[b].extra_charge, 0);
  assert.equal(reconcileTrial(fixture()).displayed, 0);
});

test('crossed or missing proofs and contradictory timings fail without echoing the input', () => {
  for (const observations of [
    {[a]:seen[b], [b]:seen[a]}, {[a]:seen[a], [b]:seen[a]}, {[a]:{}},
    {[a]:{...seen[a], display_ms:5}}, {[a]:{...seen[a], membership:-1}},
    {[a]:{...seen[a], extra_charge:'0'}}, {unexpected:seen[a]}
  ]) assert.throws(() => reconcileTrial(fixture(), observations), /^Error: invalid observation$/);
});

test('reject mixed trials, duplicate results, extra calls and partial evidence', () => {
  for (const change of [
    rows => { rows[1].backend = 'timer'; },
    rows => { rows[4].digest = digests[a]; },
    rows => { rows[5].elapsed_ms = 16; },
    rows => { rows[5].digest = digests[a]; },
    rows => { rows[7].sample = b; },
    rows => { rows.splice(9, 0, rows[8]); },
    rows => { rows.splice(5, 1); },
    rows => { rows.at(-1).core.digests[b] = digests[a]; },
    rows => { rows.at(-1).core.tool_calls++; },
    rows => { rows.at(-1).core.pending--; },
    rows => { rows.at(-1).core.phone_requests++; },
    rows => { rows.pop(); }
  ]) assert.throws(() => reconcileTrial(fixture(change), seen), /^Error: invalid trial$/);
  assert.throws(() => reconcileTrial(fixture() + fixture(), seen), /^Error: invalid trial$/);
  assert.throws(() => reconcileTrial(fixture().replace('{"phase"', 'PRIVATE'), seen), /^Error: invalid trial$/);
});
