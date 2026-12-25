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
    displayed:true, display_ms:null, membership:null, extra_charge:null});
  assert.equal(result.samples[b].accepted_to_offer_ms, 6);
  assert.doesNotMatch(JSON.stringify(result), /[0-9a-f]{64}/);
});

test('manual checks need fresh matching evidence from the worker and the response', () => {
  const checks = {[b]:'3'.repeat(64), [a]:'4'.repeat(64)};
  const log = change => fixture(rows => {
    rows.at(-1).core.checks = {...checks};
    rows.splice(-1, 0, ...[b, a].map((sample, index) => ({phase:'checked', sample, elapsed_ms:22 + index,
      backend:'isolated_core', digest:checks[sample]})));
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
    rows => { rows.splice(-2, 1); },
    rows => { delete rows.at(-1).core.checks; }
  ]) assert.throws(() => reconcileTrial(log(change)), /^Error: invalid trial$/);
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
