//! The core's commands, one per line, shared by the command-line helper (main.rs, run
//! by the server) and the browser build (wasm.rs). Positions are in the text form of
//! `Position::parse`.
//!
//!   moves <position>             the legal moves, with flags, in Python's order
//!   play <position> <move>       the position after a move (as `moves` writes it), then
//!                                the result: `-` game on, `w`/`b` winner
//!   perft <depth> <position>     node count, then milliseconds
//!   profile <name> <values>      set an evaluation profile: 15 entries joined by `;`, each
//!                                COUNTRY:pawn,knight,bishop,rook,queen,king:bonus,
//!                                then optionally TERMS:royal mobility,royal danger,threat,threat to move
//!   history <count>              the next <count> lines are the game's repetition keys
//!   afterhistory <count>         the same, for the position after a graded move
//!   eval <profile> <position>    the evaluation (White's side) and the repetition key
//!   analyze <profile> <depth> <lines> <exact roots 0|1> <max nodes|-> <exact|fixed> <position> [ms]
//!                                depth, score, counters, top lines and exactly scored root
//!                                moves; `exact` uses a fresh whole-position table, `fixed`
//!                                the profile's lasting slot table; ms caps the time
//!   analyzejson <same arguments>  the same search, answered as the JSON of Python's
//!                                analyze_position (the browser's Studio and eval bar)
//!   reviewconfig <review depth> <review nodes> <after depth> <after nodes> <deep depth>
//!                <deep nodes> <sacrifice min> <search version> <evaluation version>
//!   grade <profile> <exact|fixed> <move> <book 0|1> <recapture 0|1> <attacked 0|1> <before> <after>
//!                                Game Review's grade of one move: two lines of JSON, the
//!                                analysis before it and the analysis after it with its
//!                                move_quality (see review.rs)
//!   explain <position> <move,move,...>
//!                                what each move of a line does, as JSON (review::explain)
use crate::review::{self, Config, Ply, Searcher};
use crate::search::{analyze, evaluate, Limits, Profile, Table};
use crate::{Country, Position};
use std::collections::{HashMap, HashSet};

fn parse_profile(spec: &str) -> Option<Profile> {
    let mut values = [[0i32; 7]; 15];
    let mut bonus = [0i32; 15];
    let mut terms = [0i32; 4];
    for entry in spec.split(';') {
        let parts: Vec<&str> = entry.split(':').collect();
        if parts.len() == 2 && parts[0] == "TERMS" {
            for (i, v) in parts[1].split(',').enumerate() { if i < 4 { terms[i] = v.parse().ok()? } }
            continue;
        }
        if parts.len() != 3 { return None }
        let c = Country::parse(parts[0])? as usize;
        for (i, v) in parts[1].split(',').enumerate() { if i < 6 { values[c][i + 1] = v.parse().ok()? } }
        bonus[c] = parts[2].parse().ok()?;
    }
    let mut profile = Profile::new(&values, bonus);
    profile.terms = terms;
    Some(profile)
}

pub struct Session {
    moves: Vec<crate::Move>,
    profiles: HashMap<String, Profile>,
    tables: HashMap<String, Table>,
    history: HashSet<String>,
    after_history: HashSet<String>,
    config: Config,
}

impl Default for Session {
    fn default() -> Self {
        Session { moves: Vec::new(), profiles: HashMap::from([("play".to_string(), Profile::standard())]),
                  tables: HashMap::new(), history: HashSet::new(), after_history: HashSet::new(),
                  config: Config::default() }
    }
}

impl Session {
    /// Runs one command; `next_line` gives the lines a `history` command reads.
    pub fn handle(&mut self, line: &str, next_line: &mut dyn FnMut() -> Option<String>) -> String {
        let parts: Vec<&str> = line.split_whitespace().collect();
        if parts.is_empty() { return String::new() }
        let started = crate::now_ms();
        let elapsed = || crate::now_ms() - started;
        match parts[0] {
            "moves" => match parts.get(1).and_then(|t| Position::parse(t)) {
                Some(p) => { p.moves(&mut self.moves); self.moves.iter().map(|m| m.tagged()).collect::<Vec<_>>().join(" ") }
                None => "error bad-position".into(),
            },
            "play" => match parts.get(1).and_then(|t| Position::parse(t)) {
                Some(mut p) => {
                    p.moves(&mut self.moves);
                    match self.moves.iter().find(|m| Some(&m.tagged().as_str()) == parts.get(2)) {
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
            "perft" => match (parts.get(1).and_then(|d| d.parse().ok()), parts.get(2).and_then(|t| Position::parse(t))) {
                (Some(depth), Some(p)) => { let n = p.perft(depth); format!("{} {:.1}", n, elapsed()) }
                _ => "error".into(),
            },
            "profile" => match parts.get(2).and_then(|s| parse_profile(s)) {
                Some(prof) => { self.profiles.insert(parts[1].to_string(), prof); self.tables.remove(parts[1]); "ok".into() }
                None => "error bad-profile".into(),
            },
            "history" | "afterhistory" => {
                let count: usize = parts.get(1).and_then(|c| c.parse().ok()).unwrap_or(0);
                let keys = (0..count).filter_map(|_| next_line()).collect();
                if parts[0] == "history" { self.history = keys } else { self.after_history = keys }
                "ok".into()
            }
            "eval" => match (parts.get(1).and_then(|n| self.profiles.get(*n)), parts.get(2).and_then(|t| Position::parse(t))) {
                (Some(prof), Some(p)) => format!("{} {}", evaluate(&p, prof), p.repetition_key()),
                _ => "error".into(),
            },
            "analyze" | "analyzejson" if parts.len() >= 8 => match (self.profiles.get(parts[1]), Position::parse(parts[7])) {
                (Some(prof), Some(p)) => {
                    let deadline = parts.get(8).and_then(|ms| ms.parse::<f64>().ok()).map(|ms| started + ms);
                    let limits = Limits { nodes: parts[5].parse().ok(), deadline };
                    let mut fresh = Table::exact();
                    let table = if parts[6] == "exact" { &mut fresh }
                                else { self.tables.entry(parts[1].to_string()).or_insert_with(|| Table::new(1 << 17)) };
                    let depth: i32 = parts[2].parse().unwrap_or(1);
                    let a = analyze(&p, prof, table, &self.history, depth,
                                    parts[3].parse().unwrap_or(1), parts[4] == "1", limits);
                    if parts[0] == "analyzejson" {
                        return review::analysis_json(&p, &a, depth, elapsed().round().max(1.0) as u64, &self.config);
                    }
                    let lines: Vec<String> = a.lines.iter().map(|(s, line)| format!("{}:{}", s,
                        line.iter().map(|m| m.uci()).collect::<Vec<_>>().join(","))).collect();
                    let roots: Vec<String> = a.root_scores.iter().map(|(m, s)| format!("{}:{}", m.uci(), s)).collect();
                    format!("depth {} score {} nodes {} qnodes {} hits {} cutoffs {} sel {} ms {:.1} lines {} roots {}",
                        a.completed_depth, a.score, a.nodes, a.qnodes, a.tt_hits, a.cutoffs, a.seldepth, elapsed(),
                        if lines.is_empty() { "-".into() } else { lines.join(";") },
                        if roots.is_empty() { "-".into() } else { roots.join(",") })
                }
                _ => "error".into(),
            },
            "reviewconfig" if parts.len() >= 10 => {
                let n = |i: usize| parts[i].parse::<u64>().unwrap_or(0);
                self.config = Config { review_depth: n(1) as i32, review_nodes: n(2), after_depth: n(3) as i32,
                                       after_nodes: n(4), deep_depth: n(5) as i32, deep_nodes: n(6),
                                       sacrifice_min: n(7) as i32, search_version: parts[8].into(),
                                       evaluation_version: parts[9].into() };
                "ok".into()
            }
            "grade" if parts.len() >= 9 => {
                let (Some(prof), Some(before), Some(after)) =
                    (self.profiles.get(parts[1]), Position::parse(parts[7]), Position::parse(parts[8]))
                    else { return "error bad-input".into() };
                let table = self.tables.entry(parts[1].to_string()).or_insert_with(|| Table::new(1 << 17));
                let mut searcher = Searcher { prof, table, exact_tables: parts[2] == "exact" };
                let ply = Ply { before: &before, before_history: &self.history, after: &after,
                                after_history: &self.after_history, uci: parts[3], book: parts[4] == "1",
                                recapture: parts[5] == "1", attacked: parts[6] == "1" };
                let b = review::before_analysis(&mut searcher, &before, &self.history, &self.config);
                match review::grade_move(&mut searcher, &ply, &b, &self.config) {
                    Ok(after_json) => format!("{}\n{}", b.1, after_json),
                    Err(e) => format!("error {}", e),
                }
            }
            "explain" => match parts.get(1).and_then(|t| Position::parse(t)) {
                Some(p) => review::explain(&p, &parts.get(2).map(|l| l.split(',').collect::<Vec<_>>()).unwrap_or_default()),
                None => "error bad-position".into(),
            },
            _ => "?".into(),
        }
    }
}
