//! Reads commands, one per line (positions in the text form of `Position::parse`):
//!   moves <position>             the legal moves, with flags, sorted
//!   play <position> <move>       the position after a move (as `moves` writes it), then
//!                                the result: `-` game on, `w`/`b` winner
//!   perft <depth> <position>     node count, then milliseconds
//!   search <depth> <position>    best move, score, nodes, milliseconds
use std::io::{self, BufRead, Write};
use std::time::Instant;
use worldchess_core::{Position, Searcher};

fn main() {
    let stdin = io::stdin();
    let mut out = io::BufWriter::new(io::stdout());
    let mut moves = Vec::new();
    for line in stdin.lock().lines() {
        let line = line.unwrap();
        let parts: Vec<&str> = line.split_whitespace().collect();
        if parts.is_empty() { continue }
        let started = Instant::now();
        let reply = match parts[0] {
            "moves" => match Position::parse(parts[1]) {
                Some(p) => {
                    p.moves(&mut moves);
                    let mut list: Vec<String> = moves.iter().map(|m| m.tagged()).collect();
                    list.sort();
                    list.join(" ")
                }
                None => "error bad-position".into(),
            },
            "play" => match Position::parse(parts[1]) {
                Some(mut p) => {
                    p.moves(&mut moves);
                    match moves.iter().find(|m| m.tagged() == parts[2]) {
                        Some(&m) => {
                            p.make(m);
                            let result = match p.over { Some(Some(true)) => "b", Some(Some(false)) => "w", Some(None) => "d", None => "-" };
                            format!("{} {}", p.encode(), result)
                        }
                        None => "error illegal-move".into(),
                    }
                }
                None => "error bad-position".into(),
            },
            "perft" => {
                let p = Position::parse(parts[2]).expect("position");
                let n = p.perft(parts[1].parse().unwrap());
                format!("{} {:.1}", n, started.elapsed().as_secs_f64() * 1000.0)
            }
            "search" => {
                let p = Position::parse(parts[2]).expect("position");
                let mut s = Searcher::new();
                let (m, score) = s.best(&p, parts[1].parse().unwrap());
                format!("{} {} {} {:.1}", m.map(|m| m.uci()).unwrap_or("-".into()), score, s.nodes,
                        started.elapsed().as_secs_f64() * 1000.0)
            }
            _ => "?".into(),
        };
        writeln!(out, "{}", reply).unwrap();
        out.flush().unwrap();
    }
}
