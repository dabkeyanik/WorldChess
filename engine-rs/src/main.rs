//! The command-line helper the server runs: reads commands, one per line, and answers each
//! on one line (`grade` on two). The commands are listed in session.rs.
use std::io::{self, BufRead, Write};
use worldchess_core::session::Session;

fn main() {
    let stdin = io::stdin();
    let mut input = stdin.lock().lines();
    let mut out = io::BufWriter::new(io::stdout());
    let mut session = Session::default();
    while let Some(Ok(line)) = input.next() {
        if line.trim().is_empty() { continue }
        let reply = session.handle(&line, &mut || input.next().and_then(|l| l.ok()));
        writeln!(out, "{}", reply).unwrap();
        out.flush().unwrap();
    }
}
