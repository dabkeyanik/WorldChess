//! Reads commands, one per line (positions in the text form of `Position::parse`):
//!   moves <position>             the legal moves, with flags, in Python's order
//!   play <position> <move>       the position after a move (as `moves` writes it), then
//!                                the result: `-` game on, `w`/`b` winner
//!   perft <depth> <position>     node count, then milliseconds
//!   profile <name> <values>      set an evaluation profile: 15 entries joined by `;`, each
//!                                COUNTRY:pawn,knight,bishop,rook,queen,king:bonus
//!   history <count>              the next <count> lines are the game's repetition keys
//!   eval <profile> <position>    the evaluation (White's side) and the repetition key
//!   analyze <profile> <depth> <lines> <exact roots 0|1> <max nodes|-> <exact|fixed> <position> [ms]
//!                                depth, score, counters, top lines and exactly scored root
//!                                moves; `exact` uses a fresh whole-position table, `fixed`
//!                                the profile's lasting slot table; ms caps the time
use std::collections::{HashMap, HashSet};
use std::io::{self, BufRead, Write};
use std::time::Instant;
use worldchess_core::search::{analyze, evaluate, Limits, Profile, Table};
use worldchess_core::{Country, Position};

fn parse_profile(spec: &str) -> Option<Profile> {
    let mut values = [[0i32; 7]; 15];
    let mut bonus = [0i32; 15];
    for entry in spec.split(';') {
        let parts: Vec<&str> = entry.split(':').collect();
        if parts.len() != 3 { return None }
        let c = Country::parse(parts[0])? as usize;
        for (i, v) in parts[1].split(',').enumerate() { if i < 6 { values[c][i + 1] = v.parse().ok()? } }
        bonus[c] = parts[2].parse().ok()?;
    }
    Some(Profile::new(&values, bonus))
}

fn main() {
    let stdin = io::stdin();
    let mut input = stdin.lock().lines();
    let mut out = io::BufWriter::new(io::stdout());
    let mut moves = Vec::new();
    let mut profiles: HashMap<String, Profile> = HashMap::from([("play".to_string(), Profile::standard())]);
    let mut tables: HashMap<String, Table> = HashMap::new();
    let mut history: HashSet<String> = HashSet::new();
    while let Some(Ok(line)) = input.next() {
        let parts: Vec<&str> = line.split_whitespace().collect();
        if parts.is_empty() { continue }
        let started = Instant::now();
        let reply = match parts[0] {
            "moves" => match Position::parse(parts[1]) {
                Some(p) => { p.moves(&mut moves); moves.iter().map(|m| m.tagged()).collect::<Vec<_>>().join(" ") }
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
            "profile" => match parse_profile(parts[2]) {
                Some(prof) => { profiles.insert(parts[1].to_string(), prof); tables.remove(parts[1]); "ok".into() }
                None => "error bad-profile".into(),
            },
            "history" => {
                let count: usize = parts[1].parse().unwrap_or(0);
                history = (0..count).filter_map(|_| input.next().and_then(|l| l.ok())).collect();
                "ok".into()
            }
            "eval" => match (profiles.get(parts[1]), Position::parse(parts[2])) {
                (Some(prof), Some(p)) => format!("{} {}", evaluate(&p, prof), p.repetition_key()),
                _ => "error".into(),
            },
            "analyze" => match (profiles.get(parts[1]), Position::parse(parts[7])) {
                (Some(prof), Some(p)) => {
                    let deadline = parts.get(8).and_then(|ms| ms.parse::<u64>().ok())
                        .map(|ms| started + std::time::Duration::from_millis(ms));
                    let limits = Limits { nodes: parts[5].parse().ok(), deadline };
                    let mut fresh = Table::exact();
                    let table = if parts[6] == "exact" { &mut fresh }
                                else { tables.entry(parts[1].to_string()).or_insert_with(|| Table::new(1 << 17)) };
                    let a = analyze(&p, prof, table, &history, parts[2].parse().unwrap(), parts[3].parse().unwrap(),
                                    parts[4] == "1", limits);
                    let lines: Vec<String> = a.lines.iter().map(|(s, line)| format!("{}:{}", s,
                        line.iter().map(|m| m.uci()).collect::<Vec<_>>().join(","))).collect();
                    let roots: Vec<String> = a.root_scores.iter().map(|(m, s)| format!("{}:{}", m.uci(), s)).collect();
                    format!("depth {} score {} nodes {} qnodes {} hits {} cutoffs {} sel {} ms {:.1} lines {} roots {}",
                        a.completed_depth, a.score, a.nodes, a.qnodes, a.tt_hits, a.cutoffs, a.seldepth,
                        started.elapsed().as_secs_f64() * 1000.0,
                        if lines.is_empty() { "-".into() } else { lines.join(";") },
                        if roots.is_empty() { "-".into() } else { roots.join(",") })
                }
                _ => "error".into(),
            },
            _ => "?".into(),
        };
        writeln!(out, "{}", reply).unwrap();
        out.flush().unwrap();
    }
}
