// Changing the selection invalidates even late responses for the same device.
function createSummary(messages, render) {
  let generation = 0;
  const text = (value, fallback = messages.missing) =>
    typeof value === 'string' && value.trim() ? value : fallback;

  function metric({ label, value, sampled, stale }) {
    if (!text(value, '') || !text(sampled, '')) return { label, value: messages.missing, note: '' };
    return { label, value, note: stale ? `${messages.stale} · ${sampled}` : sampled };
  }

  function taskInfo(task) {
    if (task === null) return null;
    if (task?.visible !== true) return undefined;
    return { title: text(task.title), stage: text(task.stage), outcome: text(task.outcome, messages.unknownOutcome) };
  }

  return ({ access, phase, key }) => {
    const token = ++generation;
    if (access !== 'granted') {
      render({ message: access === 'signedOut' ? messages.signedOut : messages.revoked, loading: false });
      return;
    }
    if (phase === 'empty') {
      render({ message: messages.empty, loading: false });
      return;
    }
    render({ message: messages.loading, loading: true });
    if (phase !== 'ready' || !key) return;
    return device => {
      if (generation !== token || device?.key !== key) return;
      generation++;
      render({
        alias: text(device.alias), model: text(device.model), link: text(device.link),
        reported: text(device.reported), permit: text(device.permit, messages.unknownPermit),
        reason: text(device.reason), task: taskInfo(device.task), metrics: (device.metrics ?? []).map(metric)
      });
    };
  };
}

if (typeof module !== 'undefined') module.exports = { createSummary };
