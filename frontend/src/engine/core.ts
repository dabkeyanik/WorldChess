// The Rust core in the browser: the same rules and search the server runs (engine-rs,
// built for WebAssembly), used by Game Review, Studio and the eval bar so their searching
// costs the server nothing. Built by `npm run build:core` and in the Docker image; when it
// is missing, or the browser cannot run it, callers ask the server instead.

const cores = import.meta.glob('./*.wasm', { query: '?url', import: 'default', eager: true }) as Record<string, string>;
const coreUrl = Object.values(cores)[0];

export const coreAvailable = Boolean(coreUrl) && typeof WebAssembly === 'object' && typeof Worker === 'function';

let compiled: Promise<WebAssembly.Module> | null = null;
function loadModule(): Promise<WebAssembly.Module> {
  compiled ??= fetch(coreUrl)
    .then(response => { if (!response.ok) throw new Error(`core download: ${response.status}`); return response.arrayBuffer() })
    .then(bytes => WebAssembly.compile(bytes))
    .catch(error => { compiled = null; throw error });
  return compiled;
}

export class Cancelled extends Error { constructor() { super('cancelled'); this.name = 'CanceledError' } }

type Job = { input: string; setup: string; signal?: AbortSignal; resolve: (out: string) => void; reject: (e: Error) => void };

/** One core in its own worker; commands run one at a time, in order. A cancelled
 *  command that is already running stops the worker, which restarts for the next. */
export class Core {
  private worker: Worker | null = null;
  private ready: Promise<Worker> | null = null;
  private configured = '';
  private queue: Job[] = [];
  private running: Job | null = null;
  private nextId = 0;

  /** Runs `input` (commands joined by newlines) after `setup`, which is sent only when it
   *  differs from the last setup this core ran (it resets the search table). */
  run(input: string, setup = '', signal?: AbortSignal): Promise<string> {
    if (!coreAvailable) return Promise.reject(new Error('core unavailable'));
    if (signal?.aborted) return Promise.reject(new Cancelled());
    return new Promise((resolve, reject) => {
      const job: Job = { input, setup, signal, resolve, reject };
      signal?.addEventListener('abort', () => this.cancel(job), { once: true });
      this.queue.push(job);
      void this.pump();
    });
  }

  stop() {
    this.worker?.terminate();
    this.worker = this.ready = null;
    this.configured = '';
    for (const job of [...this.queue, ...(this.running ? [this.running] : [])]) job.reject(new Cancelled());
    this.queue = []; this.running = null;
  }

  private cancel(job: Job) {
    if (this.running === job) {
      this.worker?.terminate();
      this.worker = this.ready = null;
      this.configured = '';
      this.running = null;
      job.reject(new Cancelled());
      void this.pump();
    } else {
      const at = this.queue.indexOf(job);
      if (at >= 0) { this.queue.splice(at, 1); job.reject(new Cancelled()) }
    }
  }

  private start(): Promise<Worker> {
    this.ready ??= loadModule().then(module => new Promise<Worker>((resolve, reject) => {
      const worker = new Worker(new URL('./coreWorker.ts', import.meta.url), { type: 'module' });
      worker.onmessage = event => {
        if (event.data.type === 'ready') resolve(worker);
        else reject(new Error(event.data.message));
      };
      worker.onerror = event => reject(new Error(event.message || 'core worker failed'));
      worker.postMessage({ type: 'init', module });
      this.worker = worker;
    })).catch(error => { this.ready = null; this.worker = null; throw error });
    return this.ready;
  }

  private async pump() {
    if (this.running || !this.queue.length) return;
    const job = this.queue.shift()!;
    this.running = job;
    let worker: Worker;
    try {
      worker = await this.start();
    } catch (error) {
      if (this.running === job) { this.running = null; job.reject(error as Error) }
      void this.pump();
      return;
    }
    if (this.running !== job) return;          // cancelled while the worker started
    const id = ++this.nextId;
    const input = job.setup && job.setup !== this.configured ? `${job.setup}\n${job.input}` : job.input;
    const skip = job.setup && job.setup !== this.configured ? job.setup.split('\n').length : 0;
    worker.onmessage = event => {
      if (event.data.id !== id || this.running !== job) return;
      this.running = null;
      if (event.data.error) { this.configured = ''; job.reject(new Error(event.data.error)) }
      else {
        if (skip) this.configured = job.setup;
        job.resolve(event.data.output.split('\n').slice(skip).join('\n'));
      }
      void this.pump();
    };
    worker.onerror = event => {
      if (this.running !== job) return;
      this.worker?.terminate();
      this.worker = this.ready = null;
      this.configured = '';
      this.running = null;
      job.reject(new Error(event.message || 'core worker failed'));
      void this.pump();
    };
    worker.postMessage({ id, input });
  }
}

/** The commands that make a core answer as the server's judge (Studio, Review). */
export const judgeSetup = (settings: { profile: string; config: (string | number)[] }) =>
  `profile judge ${settings.profile}\nreviewconfig ${settings.config.join(' ')}`;

/** A repetition history, as the core's `history` command reads it. */
export const historyInput = (keys: Iterable<string>, command = 'history') => {
  const sorted = [...keys].sort();
  return [`${command} ${sorted.length}`, ...sorted].join('\n');
};
