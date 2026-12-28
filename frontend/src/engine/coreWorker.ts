/// <reference lib="webworker" />
// Runs the Rust core (engine-rs, built for WebAssembly) off the page's thread. The page
// sends the compiled module once, then commands as text (engine-rs/src/session.rs); each
// reply is the core's answer, one line per command.

type Exports = { memory: WebAssembly.Memory; wc_alloc: (n: number) => number; wc_run: (at: number, n: number) => number };
let core: Exports | null = null;
const encoder = new TextEncoder(), decoder = new TextDecoder();

function run(text: string): string {
  const { memory, wc_alloc, wc_run } = core!;
  const bytes = encoder.encode(text);
  const at = wc_alloc(bytes.length);
  new Uint8Array(memory.buffer, at, bytes.length).set(bytes);
  const out = wc_run(at, bytes.length);
  const length = new DataView(memory.buffer).getUint32(out, true);
  return decoder.decode(new Uint8Array(memory.buffer, out + 4, length).slice());
}

self.onmessage = async (event: MessageEvent) => {
  const message = event.data;
  if (message.type === 'init') {
    try {
      const instance = await WebAssembly.instantiate(message.module as WebAssembly.Module,
        { env: { wc_now: () => performance.now() } });
      core = instance.exports as unknown as Exports;
      self.postMessage({ type: 'ready' });
    } catch (error) {
      self.postMessage({ type: 'failed', message: String(error) });
    }
    return;
  }
  try {
    self.postMessage({ id: message.id, output: run(message.input) });
  } catch (error) {
    self.postMessage({ id: message.id, error: String(error) });
  }
};

export {};
