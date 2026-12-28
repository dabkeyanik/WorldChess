//! The browser build: the same commands as the helper (session.rs), through two calls.
//! JavaScript writes the input into memory from `wc_alloc`, calls `wc_run`, and reads the
//! reply at the returned address: a little-endian u32 length, then that many UTF-8 bytes.
use crate::session::Session;
use std::cell::RefCell;

#[link(wasm_import_module = "env")]
extern "C" {
    /// The page's clock, in milliseconds.
    pub fn wc_now() -> f64;
}

thread_local! {
    static SESSION: RefCell<Session> = RefCell::new(Session::default());
    static REPLY: RefCell<Vec<u8>> = const { RefCell::new(Vec::new()) };
}

/// Room for `len` bytes of input; the caller passes the address back to `wc_run`.
#[no_mangle]
pub extern "C" fn wc_alloc(len: usize) -> *mut u8 {
    let mut buffer = Vec::<u8>::with_capacity(len.max(1));
    let address = buffer.as_mut_ptr();
    std::mem::forget(buffer);
    address
}

/// Runs the commands in the input (one per line; `history` reads the lines after it) and
/// frees the input. The replies are joined by newlines.
#[no_mangle]
pub extern "C" fn wc_run(address: *mut u8, len: usize) -> *const u8 {
    let input = unsafe { Vec::from_raw_parts(address, len, len.max(1)) };
    let text = String::from_utf8_lossy(&input).into_owned();
    drop(input);
    let lines: Vec<String> = text.lines().map(str::to_string).collect();
    let mut replies = Vec::new();
    SESSION.with(|session| {
        let mut session = session.borrow_mut();
        let mut next = 0;
        while next < lines.len() {
            let line = lines[next].clone();
            next += 1;
            if line.trim().is_empty() { continue }
            replies.push(session.handle(&line, &mut || { let l = lines.get(next).cloned(); next += 1; l }));
        }
    });
    let reply = replies.join("\n").into_bytes();
    REPLY.with(|buffer| {
        let mut buffer = buffer.borrow_mut();
        buffer.clear();
        buffer.extend_from_slice(&(reply.len() as u32).to_le_bytes());
        buffer.extend_from_slice(&reply);
        buffer.as_ptr()
    })
}
