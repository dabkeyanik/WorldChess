//! Reads commands, one per line:
//!   perft <depth> <position>    node count, then milliseconds
//!   moves <position>            the legal moves, sorted
//!   search <depth> <position>   best move, score, nodes, milliseconds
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
        match parts[0] {
            "perft" => {
                let p = Position::parse(parts[2]).expect("position");
                let n = p.perft(parts[1].parse().unwrap());
                writeln!(out, "{} {:.1}", n, started.elapsed().as_secs_f64() * 1000.0).unwrap();
            }
            "moves" => {
                let p = Position::parse(parts[1]).expect("position");
                p.moves(&mut moves);
                let mut list: Vec<String> = moves.iter().map(|m| m.uci()).collect();
                list.sort();
                writeln!(out, "{}", list.join(" ")).unwrap();
            }
            "search" => {
                let p = Position::parse(parts[2]).expect("position");
                let mut s = Searcher::new();
                let (m, score) = s.best(&p, parts[1].parse().unwrap());
                writeln!(out, "{} {} {} {:.1}", m.map(|m| m.uci()).unwrap_or("-".into()), score, s.nodes,
                         started.elapsed().as_secs_f64() * 1000.0).unwrap();
            }
            _ => writeln!(out, "?").unwrap(),
        }
        out.flush().unwrap();
    }
}
