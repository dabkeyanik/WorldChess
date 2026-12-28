/// <reference lib="webworker" />
// Game Review in the browser: runs the Rust core (engine-rs, built for WebAssembly) on
// the review plan from the server, one move at a time, and posts each analysis as soon
// as it is ready. The commands are the ones engine_core.review_commands writes.

type Plan = {
  profile: string;
  config: (string | number)[];
  positions: { position: string; add: string[]; remove: string[] }[];
  plies: { move: string; book: boolean; recapture: boolean; attacked: boolean }[];
};

type Core = { run: (text: string) => string };

async function loadCore(url: string): Promise<Core> {
  const imports = { env: { wc_now: () => performance.now() } };
  // From bytes, not instantiateStreaming: that needs the server to label the file
  // application/wasm, and the core is small.
  const response = await fetch(url);
  if (!response.ok) throw new Error(`core download: ${response.status}`);
  const { instance } = await WebAssembly.instantiate(await response.arrayBuffer(), imports);
  const { memory, wc_alloc, wc_run } = instance.exports as unknown as {
    memory: WebAssembly.Memory; wc_alloc: (n: number) => number; wc_run: (at: number, n: number) => number;
  };
  const encoder = new TextEncoder(), decoder = new TextDecoder();
  return {
    run(text) {
      const bytes = encoder.encode(text);
      const at = wc_alloc(bytes.length);
      new Uint8Array(memory.buffer, at, bytes.length).set(bytes);
      const out = wc_run(at, bytes.length);
      const length = new DataView(memory.buffer).getUint32(out, true);
      return decoder.decode(new Uint8Array(memory.buffer, out + 4, length).slice());
    },
  };
}

const apply = (keys: Set<string>, step: { add: string[]; remove: string[] }) => {
  const next = new Set(keys);
  step.remove.forEach(k => next.delete(k));
  step.add.forEach(k => next.add(k));
  return next;
};

self.onmessage = async (event: MessageEvent<{ url: string; plan: Plan }>) => {
  const { url, plan } = event.data;
  try {
    const core = await loadCore(url);
    const setup = core.run(`profile judge ${plan.profile}\nreviewconfig ${plan.config.join(' ')}`);
    if (setup.split('\n').some(line => line !== 'ok')) throw new Error(`core setup: ${setup}`);
    let history = new Set<string>();
    for (let i = 0; i < plan.plies.length; i++) {
      const ply = plan.plies[i];
      history = apply(history, plan.positions[i]);
      const after = apply(history, plan.positions[i + 1]);
      const input = [
        `history ${history.size}`, ...[...history].sort(),
        `afterhistory ${after.size}`, ...[...after].sort(),
        `grade judge fixed ${ply.move} ${+ply.book} ${+ply.recapture} ${+ply.attacked} ` +
          `${plan.positions[i].position} ${plan.positions[i + 1].position}`,
      ].join('\n');
      const reply = core.run(input).split('\n');
      const [beforeJson, afterJson] = reply.slice(2);
      if (!afterJson || !beforeJson.startsWith('{')) throw new Error(`core: ${reply.slice(2).join(' ')}`);
      if (i === 0) self.postMessage({ type: 'analysis', index: 0, analysis: JSON.parse(beforeJson) });
      self.postMessage({ type: 'analysis', index: i + 1, analysis: JSON.parse(afterJson) });
    }
    self.postMessage({ type: 'done', count: plan.plies.length + 1 });
  } catch (error) {
    self.postMessage({ type: 'error', message: String(error) });
  }
};

export {};
