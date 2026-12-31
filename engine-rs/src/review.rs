//! Game Review's grading, ported from backend/app/services/analysis_engine.py
//! (`grade_move`, `material_given_up`, `_only_good_move`, `_grade`) so a review can run
//! in the browser. The server sends a review plan (`review_plan` in engine_core.py): each
//! position in the core's text form with its repetition history, and per move the facts
//! that need the Python rules (book move, recapture, whether the moving piece was attacked).
//! Analyses are written as JSON with the fields of Python's `analyze_position`.

use crate::search::{analyze, Analysis, Limits, Profile, Table, INF, MATERIAL, MATE, MATE_BOUND};
use crate::{color_of, kind_of, square_name, Move, Position, EMPTY, KING, KNIGHT, BISHOP, PAWN, QUEEN, ROOK};
use std::collections::HashSet;

pub const ENGINE_NAME: &str = "WorldChess Reversible Analysis (Rust core)";
const WIN_SCALE_CP: f64 = 1350.0;
const GRADE_SCALE_CP: f64 = 600.0;

/// `BRILLIANT_DEPTH`: Brilliant needs the sacrifice confirmed at least this deep, so only
/// the browser's deeper second pass awards it; the first pass gives the plain grade.
const BRILLIANT_DEPTH: i32 = 7;

/// Review settings, from the server (analysis_engine.REVIEW_DEPTH and the rest).
#[derive(Clone, Debug)]
pub struct Config {
    pub review_depth: i32, pub review_nodes: u64,
    pub after_depth: i32, pub after_nodes: u64,
    pub deep_depth: i32, pub deep_nodes: u64,
    pub sacrifice_min: i32,
    pub search_version: String, pub evaluation_version: String,
}

impl Default for Config {
    fn default() -> Config {
        Config { review_depth: 4, review_nodes: 120_000, after_depth: 3, after_nodes: 10_000, deep_depth: 6,
                 deep_nodes: 800_000, sacrifice_min: 200, search_version: String::new(), evaluation_version: String::new() }
    }
}

/// One move to grade.
pub struct Ply<'a> {
    pub before: &'a Position, pub before_history: &'a HashSet<String>,
    pub after: &'a Position, pub after_history: &'a HashSet<String>,
    pub uci: &'a str, pub book: bool, pub recapture: bool, pub attacked: bool,
}

// ---- JSON --------------------------------------------------------------------------

fn quote(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for c in s.chars() {
        match c { '"' => out.push_str("\\\""), '\\' => out.push_str("\\\\"), c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)), c => out.push(c) }
    }
    out.push('"');
    out
}

/// Python's `_present`: pawns, two decimals; forced results as ±99.
fn present(score: i32) -> String {
    if score.abs() >= MATE - 1000 { return if score > 0 { "99.0".into() } else { "-99.0".into() } }
    let (sign, a) = (if score < 0 { "-" } else { "" }, score.abs());
    format!("{}{}.{:02}", sign, a / 100, a % 100)
}

fn round4(x: f64) -> String { format!("{}", (x * 10_000.0).round() / 10_000.0) }

/// SAN as `GameEngine._compute_san` writes it, before the move is made.
pub fn notation(p: &Position, m: &Move, legal: &[Move]) -> String {
    let piece = p.sq[m.from as usize];
    let kind = kind_of(piece);
    if m.castle { return if m.to % 8 > m.from % 8 { "O-O".into() } else { "O-O-O".into() } }
    let dest = square_name(m.to);
    let capture = m.capture || m.ep;
    if kind == PAWN {
        return if capture { format!("{}x{}", (b'a' + m.from % 8) as char, dest) } else { dest };
    }
    let letter = match kind { ROOK => "R", KNIGHT => "N", BISHOP => "B", QUEEN => "Q", KING => "K", _ => "" };
    let rivals: Vec<u8> = legal.iter()
        .filter(|o| o.to == m.to && o.from != m.from && p.sq[o.from as usize] != EMPTY
                && kind_of(p.sq[o.from as usize]) == kind && color_of(p.sq[o.from as usize]) == color_of(piece))
        .map(|o| o.from).collect::<HashSet<u8>>().into_iter().collect();
    let disambig = if rivals.is_empty() { String::new() }
        else if rivals.iter().all(|r| r % 8 != m.from % 8) { ((b'a' + m.from % 8) as char).to_string() }
        else if rivals.iter().all(|r| r / 8 != m.from / 8) { (m.from / 8 + 1).to_string() }
        else { square_name(m.from) };
    format!("{}{}{}{}", letter, disambig, if capture { "x" } else { "" }, dest)
}

fn payload(m: &Move, notation: Option<String>) -> String {
    format!("{{\"from\":{},\"to\":{},\"promotion\":null,\"notation\":{}}}", quote(&square_name(m.from)),
            quote(&square_name(m.to)), notation.map(|n| quote(&n)).unwrap_or("null".into()))
}

/// `_annotate`: the line's moves with notation, stopping at the first that is not legal.
fn annotate(p: &Position, line: &[Move]) -> String {
    let mut position = *p;
    let mut legal = Vec::new();
    let mut out = Vec::new();
    for m in line {
        position.moves(&mut legal);
        let Some(&found) = legal.iter().find(|o| o.from == m.from && o.to == m.to) else { break };
        out.push(payload(&found, Some(notation(&position, &found, &legal))));
        position.make(found);
    }
    format!("[{}]", out.join(","))
}

/// The analysis as JSON, with the fields of Python's `analyze_position` (engine_core.analyze).
pub fn analysis_json(p: &Position, a: &Analysis, requested: i32, elapsed_ms: u64, cfg: &Config) -> String {
    let lines: Vec<(String, String, String)> = a.lines.iter().map(|(score, line)| {
        (present(*score), payload(&line[0], None), annotate(p, line))
    }).collect();
    let top: Vec<String> = lines.iter().map(|(s, m, pv)| format!("{{\"score_pawns\":{},\"move\":{},\"principal_variation\":{}}}", s, m, pv)).collect();
    let roots: Vec<String> = a.root_scores.iter().map(|(m, s)| format!("{}:{}", quote(&m.uci()), s)).collect();
    let elapsed = elapsed_ms.max(1);
    let forced = if a.score >= MATE_BOUND { "\"white\"" } else if a.score <= -MATE_BOUND { "\"black\"" } else { "null" };
    format!(concat!("{{\"score\":{},\"score_pawns\":{},\"forced_result\":{},\"best_move\":{},\"principal_variation\":{},",
                    "\"top_lines\":[{}],\"depth\":{},\"requested_depth\":{},\"root_scores\":{{{}}},\"completed_depth\":{},",
                    "\"selective_depth\":{},\"nodes\":{},\"qnodes\":{},\"nodes_per_second\":{},\"elapsed_ms\":{},",
                    "\"transposition_hits\":{},\"transposition_cutoffs\":{},\"hash_bits\":128,\"cache_hit\":false,",
                    "\"engine_clones\":0,\"all_root_moves_completed\":{},\"fallback_used\":{},\"preliminary\":{},",
                    "\"side_to_move\":{},\"engine\":{},\"search_version\":{},\"evaluation_version\":{}}}"),
            a.score, present(a.score), forced,
            lines.first().map(|l| l.1.clone()).unwrap_or("null".into()),
            lines.first().map(|l| l.2.clone()).unwrap_or("[]".into()),
            top.join(","), a.completed_depth, requested, roots.join(","), a.completed_depth,
            a.seldepth, a.nodes, a.qnodes, (a.nodes as f64 / (elapsed as f64 / 1000.0)).round() as u64, elapsed,
            a.tt_hits, a.cutoffs, a.completed_depth > 0, a.completed_depth == 0, a.completed_depth < requested,
            if p.black_to_move { "\"black\"" } else { "\"white\"" }, quote(ENGINE_NAME),
            quote(&cfg.search_version), quote(&cfg.evaluation_version))
}

// ---- material ----------------------------------------------------------------------

/// `_material`: material in `black`'s view (the king counts as nothing).
fn material(p: &Position, black: bool) -> i32 {
    p.sq.iter().filter(|&&x| x != EMPTY)
        .map(|&x| { let v = MATERIAL[kind_of(x) as usize]; if color_of(x) == black { v } else { -v } }).sum()
}

/// `_material_after_captures`.
fn material_after_captures(p: &Position, black: bool, mut alpha: i32, mut beta: i32, budget: &mut i32, qply: i32) -> i32 {
    if let Some(winner) = p.over {
        return match winner { Some(w) if w == black => 20_000, Some(_) => -20_000, None => material(p, black) };
    }
    let stand = material(p, black);
    if qply >= 8 || *budget <= 0 { return stand }
    let mine = p.black_to_move == black;
    if mine {
        if stand >= beta { return stand }
        alpha = alpha.max(stand);
    } else {
        if stand <= alpha { return stand }
        beta = beta.min(stand);
    }
    let mut best = stand;
    let mut all = Vec::new();
    p.moves(&mut all);
    let mut captures: Vec<Move> = all.into_iter().filter(|m| m.capture || m.ep).collect();
    crate::search::order(p, &mut captures);
    for m in captures {
        *budget -= 1;
        let mut c = *p;
        c.make(m);
        let value = material_after_captures(&c, black, alpha, beta, budget, qply + 1);
        if mine { best = best.max(value); alpha = alpha.max(best) } else { best = best.min(value); beta = beta.min(best) }
        if alpha >= beta { break }
    }
    best
}

/// `material_given_up`: what the move hands the opponent if they simply take, in centipawns.
pub fn material_given_up(p: &Position, m: Move) -> i32 {
    let mover = p.black_to_move;
    let start = material(p, mover);
    let mut c = *p;
    c.make(m);
    let mut budget = 5_000;
    (start - material_after_captures(&c, mover, -INF, INF, &mut budget, 0)).max(0)
}

/// `least_given_up`: the least material any legal move hands the opponent (lost anyway).
pub fn least_given_up(p: &Position) -> i32 {
    let mut legal = Vec::new();
    p.moves(&mut legal);
    legal.iter().map(|m| material_given_up(p, *m)).min().unwrap_or(0)
}

// ---- grading -----------------------------------------------------------------------

fn win_chance(score: i32) -> f64 { 0.5 + 0.5 * (score as f64 / WIN_SCALE_CP).tanh() }

/// `_expected`: the chance the mover scores, 0..1.
fn expected(score: i32, black: bool) -> f64 {
    let white = 0.5 + 0.5 * (score as f64 / GRADE_SCALE_CP).tanh();
    if black { 1.0 - white } else { white }
}

/// `REVIEW_LINES`: the best moves searched exactly; the move played, if not among them,
/// is scored by the search after it.
const REVIEW_LINES: usize = 2;

/// `GRADE_BANDS`: on the win_chance curve, set to keep live games' overall grade mix.
fn grade(regret: f64) -> &'static str {
    if regret <= 0.0131 { "best" } else if regret <= 0.0254 { "excellent" } else if regret <= 0.0489 { "good" }
    else if regret <= 0.0771 { "inaccuracy" } else if regret <= 0.1288 { "mistake" } else { "blunder" }
}

pub struct Searcher<'a> { pub prof: &'a Profile, pub table: &'a mut Table, pub exact_tables: bool }

impl Searcher<'_> {
    /// A search by node budget (no clock: a browser has none Rust can read), and its time.
    pub fn run(&mut self, p: &Position, history: &HashSet<String>, depth: i32, lines: usize, exact_roots: bool,
               nodes: u64) -> (Analysis, u64) {
        let started = crate::now_ms();
        let limits = Limits { nodes: Some(nodes), deadline: None };
        let a = if self.exact_tables {
            let mut fresh = Table::exact();
            analyze(p, self.prof, &mut fresh, history, depth, lines, exact_roots, limits)
        } else {
            analyze(p, self.prof, self.table, history, depth, lines, exact_roots, limits)
        };
        (a, (crate::now_ms() - started).round().max(1.0) as u64)
    }
}

/// The analysis before the move (with the review's settings), as `review_moves` keeps
/// for the start position.
pub fn before_analysis(s: &mut Searcher, p: &Position, history: &HashSet<String>, cfg: &Config) -> (Analysis, String) {
    let (a, ms) = s.run(p, history, cfg.review_depth, REVIEW_LINES, false, cfg.review_nodes);
    let json = analysis_json(p, &a, cfg.review_depth, ms, cfg);
    (a, json)
}

/// `grade_move`: the analysis after the move, with `move_quality`, as JSON. `before` is
/// the analysis of the position before it (from `before_analysis`).
pub fn grade_move(s: &mut Searcher, ply: &Ply, before: &(Analysis, String), cfg: &Config) -> Result<String, String> {
    let (b, _) = before;
    let p = ply.before;
    let mover_black = p.black_to_move;
    let mut legal = Vec::new();
    p.moves(&mut legal);
    let actual = *legal.iter().find(|m| m.uci() == ply.uci[..4.min(ply.uci.len())])
        .ok_or_else(|| format!("illegal move {}", ply.uci))?;
    let mut score_before = b.score;
    let mut expected_before = 0.5 + 0.5 * (score_before as f64 / GRADE_SCALE_CP).tanh();
    let best = b.lines.first().map(|(_, l)| l[0]);
    let same = best.map(|m| m.from == actual.from && m.to == actual.to).unwrap_or(false);
    // Only an under-promotion carries a letter (move generation promotes to a queen).
    let actual_key = ply.uci;
    let mut root_score = b.root_scores.iter().find(|(m, _)| m.uci() == actual_key).map(|(_, s)| *s);
    let (after_analysis, after_ms) = s.run(ply.after, ply.after_history, cfg.after_depth, REVIEW_LINES, false, cfg.after_nodes);
    // A move outside the best lines is scored by the search after it, as deep past the move.
    if root_score.is_none() && after_analysis.completed_depth == cfg.review_depth - 1 && cfg.after_depth == cfg.review_depth - 1 {
        root_score = Some(after_analysis.score);
    }
    let actual_score = root_score.unwrap_or(b.score);
    let mut after_json = analysis_json(ply.after, &after_analysis, cfg.after_depth, after_ms, cfg);
    let mut score_after = actual_score;
    let mut actual_expected = 0.5 + 0.5 * (actual_score as f64 / GRADE_SCALE_CP).tanh();
    // `_regret`: the winning chance (win_chance) the mover gave up.
    let regret_of = |before: i32, after: i32| {
        let lost = win_chance(before) - win_chance(after);
        if mover_black { (-lost).max(0.0) } else { lost.max(0.0) }
    };
    let mut regret = regret_of(score_before, actual_score);
    let verified = b.completed_depth >= 2 && root_score.is_some();
    let mut classification = if !verified { "pending" } else if same { "best" } else { grade(regret) };
    let given_up = if verified { material_given_up(p, actual) } else { 0 };
    let mut deep = false;
    if given_up >= cfg.sacrifice_min {
        let (best_deep, _) = s.run(p, ply.before_history, cfg.deep_depth, 1, false, cfg.deep_nodes);
        let (actual_deep, deep_ms) = s.run(ply.after, ply.after_history, cfg.deep_depth - 1, REVIEW_LINES, false, cfg.deep_nodes);
        if best_deep.completed_depth == cfg.deep_depth && actual_deep.completed_depth == cfg.deep_depth - 1 {
            deep = true;
            score_before = best_deep.score;
            score_after = actual_deep.score;
            expected_before = 0.5 + 0.5 * (score_before as f64 / GRADE_SCALE_CP).tanh();
            actual_expected = 0.5 + 0.5 * (score_after as f64 / GRADE_SCALE_CP).tanh();
            regret = regret_of(score_before, score_after);
            classification = grade(regret);
            after_json = analysis_json(ply.after, &actual_deep, cfg.deep_depth - 1, deep_ms, cfg);
        }
    }
    let mine_before = if mover_black { 1.0 - expected_before } else { expected_before };
    let mine_after = if mover_black { 1.0 - actual_expected } else { actual_expected };
    let others = b.root_scores.iter().filter(|(m, _)| m.uci() != actual_key)
        .map(|(_, sc)| expected(*sc, mover_black)).fold(None, |acc: Option<f64>, x| Some(acc.map_or(x, |a| a.max(x))))
        .unwrap_or(0.0);
    // A sacrifice is material another move would have kept.
    let sacrificed = if given_up >= cfg.sacrifice_min { given_up - least_given_up(p) } else { 0 };
    if deep && cfg.deep_depth >= BRILLIANT_DEPTH && (classification == "best" || classification == "excellent")
        && sacrificed >= cfg.sacrifice_min
        && others <= 0.85 && mine_after >= 0.4 {
        classification = "brilliant";
    } else if classification == "best" && only_good_move(b, mover_black, mine_before, ply, legal.len()) {
        classification = "great";
    }
    if ply.book { classification = "book" }
    let (_, before_json) = before;
    // The recommendation belongs to the position before the move.
    let best_move = field(before_json, "best_move").unwrap_or("null".into());
    let pv = field(before_json, "principal_variation").unwrap_or("[]".into());
    after_json = replace_field(&after_json, "best_move", &best_move);
    after_json = replace_field(&after_json, "principal_variation", &pv);
    let confidence = if deep { "high" } else if verified { "medium" } else { "preliminary" };
    let quality = format!(concat!("{{\"classification\":{},\"regret\":{},\"expected_before\":{},\"expected_after\":{},",
                                  "\"score_after_pawns\":{},\"material_given_up\":{},\"confidence\":{},\"completed_depth\":{}}}"),
                          quote(classification), round4(regret), round4(win_chance(score_before)),
                          round4(win_chance(score_after)), present(score_after), given_up, quote(confidence),
                          if deep { cfg.deep_depth } else { b.completed_depth });
    after_json.pop();
    Ok(format!("{},\"move_quality\":{}}}", after_json, quality))
}

/// `_only_good_move`.
fn only_good_move(b: &Analysis, mover_black: bool, mine_before: f64, ply: &Ply, legal_count: usize) -> bool {
    if !(0.15..=0.85).contains(&mine_before) { return false }
    let mut chances: Vec<f64> = b.root_scores.iter().map(|(_, s)| expected(*s, mover_black)).collect();
    chances.sort_by(|a, b| b.partial_cmp(a).unwrap());
    if legal_count < 3 || chances.len() < 2 || chances[0] - chances[1] < 0.12 { return false }
    !(ply.recapture || ply.attacked)
}

/// The JSON value of a top-level field written by `analysis_json`.
fn field(json: &str, name: &str) -> Option<String> {
    let start = json.find(&format!("\"{}\":", name))? + name.len() + 3;
    Some(json[start..start + value_len(&json[start..])].to_string())
}

fn replace_field(json: &str, name: &str, value: &str) -> String {
    let Some(at) = json.find(&format!("\"{}\":", name)) else { return json.to_string() };
    let start = at + name.len() + 3;
    let end = start + value_len(&json[start..]);
    format!("{}{}{}", &json[..start], value, &json[end..])
}

/// The length of the JSON value at the start of `s`.
fn value_len(s: &str) -> usize {
    let (mut depth, mut in_string, mut escaped) = (0i32, false, false);
    for (i, c) in s.char_indices() {
        if in_string {
            if escaped { escaped = false } else if c == '\\' { escaped = true } else if c == '"' { in_string = false }
            continue;
        }
        match c {
            '"' => in_string = true,
            '{' | '[' => depth += 1,
            '}' | ']' => { if depth == 0 { return i } depth -= 1; if depth == 0 { return i + 1 } }
            ',' if depth == 0 => return i,
            _ => {}
        }
    }
    s.len()
}

// ---- Explanations --------------------------------------------------------------------

fn kind_name(piece: u8) -> &'static str {
    match kind_of(piece) { PAWN => "pawn", KNIGHT => "knight", BISHOP => "bishop", ROOK => "rook", QUEEN => "queen", _ => "king" }
}

fn side_name(black: bool) -> &'static str { if black { "black" } else { "white" } }

/// The ids of the pieces a side's poison will kill (Australia), in a position.
fn poisoned(p: &Position) -> HashSet<u8> {
    p.state.iter().flat_map(|st| st.poison[..st.poison_len as usize].iter().map(|e| e.id)).collect()
}

/// What each move of a line does to the board, as JSON for Game Review's sentences
/// (the `explain` command): the pieces it takes or loses by any country's rule, pieces
/// that change type or appear, pieces poisoned, and the winner if the line ends the game.
/// Moves are `from`+`to` squares (`e2e4`); the line stops at the first that is not legal.
pub fn explain(start: &Position, line: &[&str]) -> String {
    let mut p = *start;
    let mut legal = Vec::new();
    let mut out = Vec::new();
    for text in line {
        if p.over.is_some() { break }
        p.moves(&mut legal);
        let Some(&m) = legal.iter().find(|o| o.uci() == *text) else { break };
        let san = notation(&p, &m, &legal);
        let mover = p.black_to_move;
        let (before, poison_before) = (p, poisoned(&p));
        p.make(m);
        let mut changes = Vec::new();
        let change = |what: &str, piece: u8, square: usize, extra: &str| format!(
            "{{\"type\":{},\"color\":{},\"country\":{},\"piece\":{},\"square\":{}{}}}", quote(what),
            quote(side_name(color_of(piece))), quote(p.countries[color_of(piece) as usize].name()),
            quote(kind_name(piece)), quote(&square_name(square as u8)), extra);
        for s in 0..64 {
            let piece = before.sq[s];
            if piece == EMPTY { continue }
            match p.square_of(before.id[s]) {
                None => changes.push(change("lost", piece, s, "")),
                Some(now) if kind_of(p.sq[now]) != kind_of(piece) =>
                    changes.push(change("became", p.sq[now], now, &format!(",\"was\":{}", quote(kind_name(piece))))),
                Some(now) if !poison_before.contains(&before.id[s]) && poisoned(&p).contains(&before.id[s]) =>
                    changes.push(change("poisoned", p.sq[now], now, "")),
                _ => {}
            }
        }
        for s in 0..64 {
            if p.sq[s] != EMPTY && before.square_of(p.id[s]).is_none() { changes.push(change("appeared", p.sq[s], s, "")) }
        }
        let winner = match p.over { Some(Some(black)) => quote(side_name(black)), _ => "null".into() };
        out.push(format!("{{\"move\":{},\"color\":{},\"piece\":{},\"changes\":[{}],\"winner\":{}}}",
            payload(&m, Some(san)), quote(side_name(mover)), quote(kind_name(before.sq[m.from as usize])),
            changes.join(","), winner));
    }
    format!("[{}]", out.join(","))
}
