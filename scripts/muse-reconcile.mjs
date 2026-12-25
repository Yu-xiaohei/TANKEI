// Operator-only: one paired Core trial and independently transcribed observations.
// This module cannot issue a request, acknowledge an event, or change the work board.
import {isDeepStrictEqual} from 'node:util';

const places = {'sample-a':'样例地点 A', 'sample-b':'样例地点 B'};
const names = Object.keys(places);
const invalid = () => { throw new Error('invalid trial'); };
const duration = n => Number.isSafeInteger(n) && n >= 0;
const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const badObservation = () => { throw new Error('invalid observation'); };

// Browser and service monotonic clocks have different origins. A request starts
// after its prompt is copied; a response precedes the operator's sighting.
function operatorTimes(rows, observations) {
  let lower = -Infinity, upper = Infinity;
  const samples = {};
  const hasAcceptance = names.some(name => Object.hasOwn(observations[name]?.marks ?? {}, 'accepted'));
  for (const [name, row] of rows) {
    const item = observations[name], marks = item?.marks;
    if (!item?.check_digest || row.checkStarted === undefined || !record(marks)) badObservation();
    const {copy, sent, auto, ask, asked, seen} = marks;
    const keys = ['copy', 'sent', ...(hasAcceptance ? ['accepted'] : []),
      ...(Object.hasOwn(marks, 'auto') ? ['auto'] : []), 'ask', 'asked', 'seen'];
    if (!isDeepStrictEqual(Object.keys(marks).sort(), [...keys].sort()) ||
        keys.some((k, i) => !duration(marks[k]) || marks[k] > 1800000 || (i && marks[k] < marks[keys[i-1]]))) {
      badObservation();
    }
    lower = Math.max(lower, copy - (row.accepted - row.commit_ms), ask - row.checkStarted);
    upper = Math.min(upper, seen - row.checkOffered);
    if (hasAcceptance) upper = Math.min(upper, marks.accepted - row.accepted);
    if (auto !== undefined) {
      if (row.firstOffer !== 'before_check') badObservation();
      upper = Math.min(upper, auto - row.offered);
    }
    // An earlier failed attempt has no reliable start time for the accepted request.
    const repeated = item.submission_attempts > 1;
    samples[name] = {before_lookup:auto !== undefined, first_seen_ms:repeated ? null : (auto ?? seen) - sent,
      lookup_seen_ms:seen - asked, until_lookup_ms:repeated ? null : asked - sent,
      submit_mark_gap_ms:repeated ? null : sent - copy, lookup_mark_gap_ms:asked - ask};
  }
  if (lower > upper) badObservation();
  const [first, second] = rows.values();
  const [a, b] = names.map(name => observations[name].marks);
  if (hasAcceptance && (a.accepted > b.copy || b.seen > a.ask)) badObservation();
  const repeated = names.some(name => observations[name].submission_attempts > 1);
  const reverseMarks = repeated || a.sent === b.sent || a.asked === b.asked ? null :
    (a.sent < b.sent) !== (a.asked < b.asked);
  return {reverse_lookup:first.checkOrder > second.checkOrder, reverse_marks:reverseMarks, samples};
}

function parse(log) {
  if (typeof log !== 'string' || log.length > 262144) invalid();
  const lines = log.trim().split(/\r?\n/);
  if (lines.shift() !== 'trial ready' || !/^trial stopped: (sigterm|expired)$/.test(lines.pop())) invalid();
  try {
    return lines.map(line => JSON.parse(line));
  } catch {
    invalid(); // JSON parser errors can contain excerpts of the operator log.
  }
}

export function reconcileTrial(log, observations = {}) {
  const events = parse(log);
  const summary = events.pop();
  const digests = summary?.core?.digests;
  const checks = summary?.core?.checks;
  const validHash = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
  if (!record(digests) || !isDeepStrictEqual(Object.keys(digests).sort(), names) ||
      !names.every(name => validHash(digests[name])) ||
      digests[names[0]] === digests[names[1]] ||
      !isDeepStrictEqual(summary, {core:{tasks:2, pending:2, tool_calls:2, wrong_origin:2,
        phone_requests:0, unconfirmed:2, digests, ...(checks ? {checks} : {})}})) invalid();
  if (checks !== undefined && (!record(checks) || !Object.keys(checks).length ||
      Object.keys(checks).some(key => !names.includes(key) || !validHash(checks[key])) ||
      new Set([...Object.values(digests), ...Object.values(checks)]).size !== 2 + Object.keys(checks).length)) invalid();

  const order = [], rows = new Map();
  let previous = 0, checkOrder = 0;
  for (const event of events) {
    if (!record(event) || event.backend !== 'isolated_core') invalid();
    const {phase, sample, elapsed_ms:at, commit_ms, digest} = event;
    if (!duration(at) || at < previous) invalid();
    previous = at;
    if (phase === 'discovery' && sample === undefined) continue;
    if (!names.includes(sample)) invalid();
    const row = rows.get(sample);
    if (phase === 'accepted') {
      if (row || !duration(commit_ms) || commit_ms > at) invalid();
      rows.set(sample, {accepted:at, commit_ms});
      order.unshift(sample);
    } else if (!row || row.closed) invalid();
    else if (row.queryClosed &&
        !['read','wait','stream','offered','check_offered','closure_offered'].includes(phase)) invalid();
    else if (phase === 'closed') row.closed = true;
    else if (['read', 'wait', 'stream'].includes(phase)) row.queried = true;
    else if (phase === 'query_not_ready' && row.completed === undefined) continue;
    else if (phase === 'query_used' && (row.checked || row.checkStarted !== undefined)) continue;
    else if (phase === 'completed') {
      if (rows.size !== 2 || order.shift() !== sample || digest !== digests[sample]) invalid();
      row.completed = at;
    } else if (phase === 'offered') {
      if ((!row.queried && !row.checked) || row.completed === undefined || row.offered !== undefined ||
          digest !== digests[sample]) invalid();
      row.offered = at;
      // The check and both offers may have the same timestamp. Preserve log order.
      row.firstOffer = row.checked ? 'after_check' : 'before_check';
    } else if (phase === 'check_started') {
      if (row.completed === undefined || row.checked || row.checkStarted !== undefined) invalid();
      row.checkStarted = at;
      row.checkOrder = ++checkOrder;
    } else if (phase === 'checked') {
      if (row.completed === undefined || row.checked || !digest || digest !== checks?.[sample]) invalid();
      row.checked = true;
      if (row.checkStarted !== undefined) row.checkProcessing = at - row.checkStarted;
    } else if (phase === 'query_closed') {
      if (!row.checked || row.checkStarted === undefined || row.checkOffered !== undefined) invalid();
      row.queryClosed = true;
    } else if (phase === 'check_offered') {
      if (!row.checked || row.offered === undefined || row.checkOffered !== undefined ||
          digest !== checks[sample]) invalid();
      row.checkOffered = at;
    } else if (phase === 'closure_offered') {
      if (!row.queryClosed || row.checkOffered === undefined || row.closureOffered) invalid();
      row.closureOffered = true;
    } else invalid();
  }
  if (rows.size !== 2) invalid();
  for (const [name, row] of rows) {
    if (row.offered === undefined || !!row.checked !== !!checks?.[name] ||
        (row.checkStarted !== undefined && !row.checked)) invalid();
  }

  if (!record(observations) || Object.keys(observations).some(key => !names.includes(key))) {
    throw new Error('invalid observation');
  }
  const samples = {};
  let checksOffered = 0, checksDisplayed = 0;
  for (const name of names) {
    const {accepted, completed, offered, commit_ms, firstOffer, checkOffered, checkProcessing} = rows.get(name);
    const seen = Object.hasOwn(observations, name) ? observations[name] : undefined;
    if (Object.hasOwn(observations, name) && (!record(seen) || !Object.hasOwn(seen, 'digest') ||
        seen.digest !== digests[name] || Object.keys(seen).some(key =>
          !['digest', 'check_digest', 'place', 'display_ms', 'check_display_ms', 'membership', 'extra_charge', 'marks', 'submission_attempts'].includes(key)) ||
        (Object.hasOwn(seen, 'place') && seen.place !== places[name]) ||
        (Object.hasOwn(seen, 'submission_attempts') &&
          (!record(seen.marks) || !Number.isSafeInteger(seen.submission_attempts) || seen.submission_attempts < 1)) ||
        (seen.check_digest != null && (checkOffered === undefined || seen.check_digest !== checks?.[name])) ||
        (seen.check_display_ms != null && (!seen.check_digest || !duration(seen.check_display_ms) ||
          seen.check_display_ms < checkOffered - accepted)) ||
        (seen.display_ms != null && (!duration(seen.display_ms) || seen.display_ms < offered - accepted)) ||
        [seen.membership, seen.extra_charge].some(n => n != null && (!Number.isFinite(n) || n < 0)))) {
      throw new Error('invalid observation');
    }
    if (checkOffered !== undefined) checksOffered++;
    if (seen?.check_digest) checksDisplayed++;
    samples[name] = {commit_ms, accepted_to_offer_ms:offered - accepted, completed_to_offer_ms:offered - completed,
      first_offer:firstOffer, accepted_to_check_offer_ms:checkOffered === undefined ? null : checkOffered - accepted,
      check_processing_ms:checkProcessing ?? null,
      check_displayed:!!seen?.check_digest, check_display_ms:seen?.check_display_ms ?? null,
      displayed:!!seen, display_ms:seen?.display_ms ?? null, membership:seen?.membership ?? null,
      extra_charge:seen?.extra_charge ?? null};
  }
  const report = {displayed:Object.keys(observations).length, checked:Object.keys(checks ?? {}).length,
    checks_offered:checksOffered, checks_displayed:checksDisplayed, timed_sample_lookups:0,
    closed_after_check:[...rows.values()].filter(row => row.queryClosed).length,
    closures_offered:[...rows.values()].filter(row => row.closureOffered).length,
    pending:summary.core.pending, samples};
  if (Object.values(observations).some(item => Object.hasOwn(item, 'marks'))) {
    report.operator = operatorTimes(rows, observations);
    // Only evidence coverage. This cannot verify a platform identity or issue a receipt.
    report.timed_sample_lookups = names.filter(name =>
      Object.hasOwn(observations[name], 'place') && samples[name].check_displayed &&
      duration(report.operator.samples[name].lookup_seen_ms)).length;
  }
  return report;
}
