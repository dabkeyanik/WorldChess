//! The analysis search, ported line for line from backend/app/services/analysis_engine.py:
//! evaluation, transposition table, repetition, quiescence, principal-variation search
//! with late-move reductions and null-move pruning, killer and history ordering, and the
//! MultiPV root. Scores are from White's side (White maximises), as in Python.
//!
//! Piece values and army bonuses are not built in: callers pass them (`Profile`), so the
//! values fitted in Python stay the only copy.

use crate::{color_of, kind_of, square_name, Country, Move, Position, BISHOP, DOLL, EMPTY, KING, KIND,
            KNIGHT, MOVED, PAWN, QUEEN, ROOK};
use std::collections::{HashMap, HashSet};

pub const INF: i32 = 1_000_000;
pub const MATE: i32 = 100_000;
pub const MATE_BOUND: i32 = MATE - 1000;
const MAX_QPLY: i32 = 4;
/// The deepest a search may be asked for (bots stop by their node budget well before).
pub const MAX_DEPTH: i32 = 30;
/// Half-width of the first root window around the last iteration's score.
const ASPIRATION: i32 = 40;
/// Pruning near the end of a line, for play only (`Profile::prunes`; not in the main line,
/// not with the royal piece attacked):
/// a position this far past the window per remaining half-move is taken as decided
/// (reverse futility); a quiet move this far short of it is skipped (futility); and after
/// LATE_MOVES[depth] moves, the remaining quiet ones are skipped (late-move pruning).
const REVERSE_FUTILITY: i32 = 120;
const FUTILITY: i32 = 160;
const LATE_MOVES: [usize; 4] = [0, 8, 14, 24];
const MAX_PLY: i32 = 64;
/// Move ordering values (PIECE_VALUE): the king counts as 20,000.
const PIECE_VALUE: [i32; 7] = [0, 100, 320, 335, 510, 930, 20_000];
/// Material for the evaluation (MATERIAL): the king counts as nothing.
pub const MATERIAL: [i32; 7] = [0, 100, 320, 335, 510, 930, 0];
/// `OPENING_MATERIAL` / `ENDGAME_MATERIAL`: non-pawn material at which a game is still an
/// opening, and from which it is an endgame (the king-mobility term fades in between).
const OPENING_MATERIAL: i32 = 6000;
const ENDGAME_MATERIAL: i32 = 1300;
const COUNTRIES: usize = 15;

// ---- evaluation -------------------------------------------------------------------

/// One evaluation profile: per country, the value of each piece type (index 1..=6 for
/// pawn, knight, bishop, rook, queen, king) and the army constant.
#[derive(Clone)]
pub struct Profile {
    tables: Box<[[[i32; 64]; 7]; COUNTRIES]>,
    bonus: [i32; COUNTRIES],
    /// The judge-only terms' weights (`judge_terms`): royal mobility, royal danger,
    /// threat, threat to move. All zero for play.
    pub terms: [i32; 4],
}

impl Profile {
    /// The bots' play profile (no judge terms) searches with the pruning below
    /// (`REVERSE_FUTILITY`, `FUTILITY`, `LATE_MOVES`) and, for one line, an aspiration
    /// window at the root. Game Review and Studio (the judge profile) search without
    /// them, so their grades and scores stay as they were measured.
    pub fn prunes(&self) -> bool { self.terms == [0; 4] }

    pub fn new(values: &[[i32; 7]; COUNTRIES], bonus: [i32; COUNTRIES]) -> Profile {
        let mut tables = Box::new([[[0; 64]; 7]; COUNTRIES]);
        for c in 0..COUNTRIES {
            for kind in 1..7 {
                let weight = if kind == KNIGHT as usize || kind == BISHOP as usize { 5.0 } else { 2.0 };
                for s in 0..64 {
                    let (f, r) = ((s % 8) as f64, (s / 8) as f64);
                    // _square_values: int() truncates toward zero
                    tables[c][kind][s] = values[c][kind] + ((7.0 - ((f - 3.5).abs() + (r - 3.5).abs())) * weight) as i32;
                }
            }
        }
        Profile { tables, bonus, terms: [0; 4] }
    }

    /// The standard values for every country (the bots' "play" profile).
    pub fn standard() -> Profile { Profile::new(&[MATERIAL; COUNTRIES], [0; COUNTRIES]) }
}

/// `_evaluate`: from White's side.
pub fn evaluate(p: &Position, prof: &Profile) -> i32 {
    if let Some(winner) = p.over {
        return match winner { Some(false) => MATE, Some(true) => -MATE, None => 0 };
    }
    let mut total = if p.black_to_move { -10 } else { 10 };
    let (wc, bc) = (p.countries[0] as usize, p.countries[1] as usize);
    total += prof.bonus[wc] - prof.bonus[bc];
    for s in 0..64 {
        let x = p.sq[s];
        if x == EMPTY { continue }
        if color_of(x) { total -= prof.tables[bc][kind_of(x) as usize][s] } else { total += prof.tables[wc][kind_of(x) as usize][s] }
    }
    for side in 0..2 {
        let sign = if side == 0 { 1 } else { -1 };
        let st = &p.state[side];
        match p.countries[side] {
            Country::Australia => total -= sign * 90 * st.poison_len as i32,
            Country::Colombia if st.boss != 0 => {
                let distance = match st.target { Some(t) => ((st.boss_square / 8) as i32 - (t / 8) as i32).abs(), None => 7 };
                total += sign * (180 - distance * 18);
            }
            Country::France if !st.queen_removed => {
                let remaining = (st.queen_killed_at - st.move_count).max(0);
                total -= sign * (180 - remaining * 12).max(0);
            }
            _ => {}
        }
    }
    if prof.terms != [0; 4] { total += judge_terms(p, &prof.terms) }
    total
}

// ---- judge-only terms (analysis_engine._judge_terms) ---------------------------------

const TERM_VALUE: [i32; 7] = [0, 100, 320, 335, 510, 930, 0];
const KNIGHT_STEPS: [(i32, i32); 8] = [(1, 2), (2, 1), (-1, 2), (-2, 1), (1, -2), (2, -1), (-1, -2), (-2, -1)];
const DIAGONALS: [(i32, i32); 4] = [(1, 1), (1, -1), (-1, 1), (-1, -1)];
const LINES: [(i32, i32); 4] = [(1, 0), (-1, 0), (0, 1), (0, -1)];

#[inline] fn on(x: i32, y: i32) -> bool { (0..8).contains(&x) && (0..8).contains(&y) }
#[inline] fn mine(p: &Position, s: usize, black: bool) -> bool { p.sq[s] != EMPTY && color_of(p.sq[s]) == black }

/// `_king_square`: Ndongo's two queens are not counted (losing one makes the other king).
fn king_square(p: &Position, black: bool) -> Option<usize> {
    (0..64).find(|&s| mine(p, s, black) && kind_of(p.sq[s]) == KING)
}

/// `_explosions`: the best gain of one exploding capture (centipawns, at least 0) and how
/// many exploding captures would take the enemy royal piece.
fn explosions(p: &Position, black: bool) -> (i32, i32) {
    let (piece, steps, sliding, radius, own_too): (u8, &[(i32, i32)], bool, i32, bool) = match p.country(black) {
        Country::Germany => (KNIGHT, &KNIGHT_STEPS, false, 1, false),
        Country::Saudi | Country::Japan => (BISHOP, &DIAGONALS, true, 1, false),
        Country::Jeff => (QUEEN, &LINES, true, 2, true),
        _ => return (0, 0),
    };
    let protected = match p.country(!black) { Country::Usa => ROOK, Country::India => KNIGHT, _ => EMPTY };
    let royal = king_square(p, !black);
    let (mut best, mut danger) = (0, 0);
    let mut targets = Vec::with_capacity(16);
    for s in 0..64 {
        if !mine(p, s, black) || kind_of(p.sq[s]) != piece { continue }
        let (f, r) = ((s % 8) as i32, (s / 8) as i32);
        targets.clear();
        for &(a, b) in steps {
            let (mut x, mut y) = (f + a, r + b);
            while on(x, y) {
                let t = (x + y * 8) as usize;
                targets.push(t);
                if !sliding || p.sq[t] != EMPTY { break }
                x += a; y += b;
            }
        }
        for &t in &targets {
            let victim = p.sq[t];
            if victim == EMPTY || color_of(victim) == black || kind_of(victim) == protected { continue }
            let (mut gain, mut kills) = (-TERM_VALUE[piece as usize], false);
            let (tf, tr) = ((t % 8) as i32, (t / 8) as i32);
            for u in (tf - radius).max(0)..=(tf + radius).min(7) {
                for v in (tr - radius).max(0)..=(tr + radius).min(7) {
                    let n = (u + v * 8) as usize;
                    if p.sq[n] == EMPTY || n == s { continue }
                    if color_of(p.sq[n]) != black {
                        gain += TERM_VALUE[kind_of(p.sq[n]) as usize];
                        kills |= Some(n) == royal;
                    } else if own_too {
                        gain -= TERM_VALUE[kind_of(p.sq[n]) as usize];
                    }
                }
            }
            best = best.max(gain);
            danger += kills as i32;
        }
    }
    (best, danger)
}

/// `_royal_mobility`: squares the UK, French or Vatican royal piece can move to.
fn royal_mobility(p: &Position, black: bool) -> i32 {
    let Some(s) = king_square(p, black) else { return 0 };
    let country = p.country(black);
    let (f, r) = ((s % 8) as i32, (s / 8) as i32);
    let free = |x: i32, y: i32| on(x, y) && !mine(p, (x + y * 8) as usize, black);
    let mut reach = 0u64;
    for &(a, b) in DIAGONALS.iter().chain(LINES.iter()) {
        if country == Country::Uk {
            let (mut x, mut y) = (f + a, r + b);
            while free(x, y) {
                reach |= 1 << (x + y * 8);
                if p.sq[(x + y * 8) as usize] != EMPTY { break }
                x += a; y += b;
            }
        } else {
            if free(f + a, r + b) { reach |= 1 << (f + a + (r + b) * 8) }
            if country == Country::Vatican && free(f + 2 * a, r + 2 * b) && p.sq[(f + a + (r + b) * 8) as usize] == EMPTY {
                reach |= 1 << (f + 2 * a + (r + 2 * b) * 8);
            }
        }
    }
    if country == Country::France {
        for &(a, b) in &KNIGHT_STEPS { if free(f + a, r + b) { reach |= 1 << (f + a + (r + b) * 8) } }
    }
    reach.count_ones() as i32
}

/// `_judge_terms`: what exploding captures threaten and how freely unusual royal pieces move.
fn judge_terms(p: &Position, w: &[i32; 4]) -> i32 {
    let (mut total, mut threat, mut royal) = (0, 0, 0);
    for black in [false, true] {
        let sign = if black { -1 } else { 1 };
        match p.country(black) {
            Country::Germany | Country::Saudi | Country::Japan | Country::Jeff => {
                let (gain, danger) = explosions(p, black);
                total += sign * w[1] * danger;
                threat += sign * w[2] * gain;
                if black == p.black_to_move { threat += sign * w[3] * gain }
            }
            Country::Uk | Country::France | Country::Vatican => royal += sign * w[0] * royal_mobility(p, black),
            _ => {}
        }
    }
    // A free king is worth something once the pieces come off, nothing while the board is
    // full: scaled from none at the opening's material to all of it at the endgame's.
    if royal == 0 { return total + threat / 100 }
    let non_pawn: i32 = p.sq.iter().filter(|&&x| x != EMPTY && kind_of(x) != 1).map(|&x| MATERIAL[kind_of(x) as usize]).sum();
    let span = OPENING_MATERIAL - ENDGAME_MATERIAL;
    royal *= (OPENING_MATERIAL - non_pawn).clamp(0, span);
    total + royal / span + threat / 100
}

fn terminal_score(p: &Position, prof: &Profile, ply: i32) -> i32 {
    let mut score = evaluate(p, prof);
    if score.abs() >= MATE { score += if score > 0 { -ply } else { ply } }
    score
}

// ---- position identity ------------------------------------------------------------

/// Random numbers for `Position::key`, one per square and piece byte (kind, colour, moved and
/// nesting-doll bits: below 64), from splitmix64.
static ZOBRIST: [[u64; 64]; 64] = {
    let mut table = [[0u64; 64]; 64];
    let mut state = 0x5EA7_C4u64;
    let mut s = 0;
    while s < 64 {
        let mut x = 0;
        while x < 64 {
            state = state.wrapping_add(0x9E37_79B9_7F4A_7C15);
            let mut z = state;
            z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
            z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
            table[s][x] = z ^ (z >> 31);
            x += 1;
        }
        s += 1;
    }
    table
};

#[inline]
fn mix(h: u64, v: u64) -> u64 {
    // splitmix64 over the running value: order-dependent and well spread.
    let mut z = h ^ v.wrapping_add(0x9E37_79B9_7F4A_7C15).wrapping_add(h << 6).wrapping_add(h >> 2);
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    z ^ (z >> 31)
}

impl Position {
    /// The search identity (Python's `SearchPosition.hash`): pieces with their moved and
    /// nesting-doll flags, side to move, en passant, countries and every rule counter.
    pub fn key(&self) -> u64 {
        // Pieces: one random number per (square, piece) combined by XOR; then the rule
        // counters, each folded in with one multiply, and a final mix to spread them.
        let mut h = 0x5EA7_C4u64;
        for s in 0..64 {
            let x = self.sq[s];
            if x != EMPTY { h ^= ZOBRIST[s][(x & (KIND | crate::BLACK | MOVED | DOLL)) as usize] }
        }
        let fold = |h: u64, v: u64| (h ^ v).wrapping_mul(0x9E37_79B9_7F4A_7C15).rotate_left(29);
        h = fold(h, 1000 + self.black_to_move as u64);
        h = fold(h, 2000 + self.ep.map(|e| e as u64).unwrap_or(99));
        h = fold(h, 3000 + (self.countries[0] as u64) * 16 + self.countries[1] as u64);
        for st in &self.state {
            // The counters packed into two words, each in bits of its own (32-bit counters
            // whole; squares and small counts in a byte).
            let counts = (st.move_count as u32 as u64) | ((st.queen_killed_at as u32 as u64) << 32);
            let rest = (st.bishop_count as u32 as u64 & 0xFFFF) | ((st.half_move_clock as u32 as u64 & 0xFFFF) << 16)
                | ((st.nesting_index as u64) << 32) | ((if st.boss == 0 { 0xFF } else { st.boss_square } as u64) << 40)
                | ((st.target.unwrap_or(0xFF) as u64) << 48) | ((st.poison_len as u64 & 0x1F) << 56)
                | ((st.queen_removed as u64) << 61) | ((st.nesting_started as u64) << 62) | ((st.boss_dead as u64) << 63)
                ^ ((st.boss_selected as u64) << 39);
            h = fold(fold(h, counts), rest);
            for e in &st.poison[..st.poison_len as usize] {
                let at = self.square_of(e.id).map(|s| s as u64).unwrap_or(99);
                h = fold(h, (at << 40) ^ ((e.expiry as u32 as u64) << 8) ^ ((e.cure_rank as u64) << 1) ^ e.left_home as u64);
            }
        }
        mix(h, 0)
    }

    /// `GameEngine._repetition_key`, character for character.
    pub fn repetition_key(&self) -> String {
        const NAMES: [&str; 7] = ["", "pawn", "knight", "bishop", "rook", "queen", "king"];
        let mut pieces: Vec<(&str, &str, String, bool)> = (0..64).filter(|&s| self.sq[s] != EMPTY).map(|s| {
            let x = self.sq[s];
            (if color_of(x) { "black" } else { "white" }, NAMES[kind_of(x) as usize], square_name(s as u8), x & MOVED != 0)
        }).collect();
        pieces.sort();
        let piece_list: Vec<String> = pieces.iter().map(|(c, k, s, m)| format!("[\"{c}\",\"{k}\",\"{s}\",{m}]")).collect();
        let name = |s: Option<u8>| s.map(|s| format!("\"{}\"", square_name(s))).unwrap_or("null".into());
        let rules: Vec<String> = (0..2).map(|side| {
            let st = &self.state[side];
            match self.countries[side] {
                Country::France if st.queen_removed => format!("{{\"queen_killed_at_move\":{},\"queen_removed\":true}}", st.queen_killed_at),
                Country::France => format!("{{\"moves_until_queen_removal\":{},\"queen_killed_at_move\":{},\"queen_removed\":false}}",
                                           (st.queen_killed_at - st.move_count).max(0), st.queen_killed_at),
                Country::Russia => format!("{{\"_nesting_index\":{},\"_nesting_started\":{}}}", st.nesting_index, st.nesting_started),
                Country::Australia => {
                    let entries: Vec<String> = st.poison[..st.poison_len as usize].iter().filter_map(|e| {
                        self.square_of(e.id).map(|at| format!("{{\"cure_rank\":{},\"expiry\":{},\"left_home\":{},\"position\":\"{}\"}}",
                            e.cure_rank, (e.expiry - st.half_move_clock).max(0), e.left_home, square_name(at as u8)))
                    }).collect();
                    format!("{{\"_bishop_count\":{},\"poisoned\":[{}]}}", st.bishop_count, entries.join(","))
                }
                Country::Colombia => format!("{{\"cartel_boss\":{},\"cartel_boss_dead\":{},\"cartel_boss_selected\":{},\"target_square\":{}}}",
                    if st.boss == 0 { "null".to_string() } else { name(Some(st.boss_square)) }, st.boss_dead, st.boss_selected, name(st.target)),
                _ => "{}".to_string(),
            }
        }).collect();
        format!("{{\"en_passant\":{},\"pieces\":[{}],\"rules\":[{}],\"turn\":\"{}\"}}", name(self.ep), piece_list.join(","),
                rules.join(","), if self.black_to_move { "black" } else { "white" })
    }
}

// ---- transposition table ----------------------------------------------------------

#[derive(Clone, Copy, Debug)]
pub struct Entry { pub key: u64, pub depth: i32, pub score: i32, pub bound: Bound, pub best: Option<(u8, u8)>, pub generation: u32 }

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Bound { Exact, Lower, Upper }

/// Python's TranspositionTable: one entry per slot, kept unless the newcomer searched at
/// least as deep or belongs to a newer search. `exact` keys slots by the whole position
/// instead, so results never depend on which positions share a slot (used to compare
/// with Python run the same way).
pub struct Table { slots: Vec<Option<Entry>>, exact: Option<HashMap<u64, Entry>>, pub generation: u32 }

impl Table {
    pub fn new(size: usize) -> Table { Table { slots: vec![None; size], exact: None, generation: 0 } }
    pub fn exact() -> Table { Table { slots: Vec::new(), exact: Some(HashMap::new()), generation: 0 } }
    pub fn new_search(&mut self) -> u32 { self.generation += 1; self.generation }
    pub fn get(&self, key: u64) -> Option<Entry> {
        match &self.exact {
            Some(map) => map.get(&key).copied(),
            None => self.slots[(key % self.slots.len() as u64) as usize].filter(|e| e.key == key),
        }
    }
    pub fn put(&mut self, e: Entry) {
        let keep = |old: Option<&Entry>| match old { None => true, Some(o) => e.depth >= o.depth || e.generation > o.generation };
        match &mut self.exact {
            Some(map) => if keep(map.get(&e.key)) { map.insert(e.key, e); },
            None => {
                let i = (e.key % self.slots.len() as u64) as usize;
                if keep(self.slots[i].as_ref()) { self.slots[i] = Some(e) }
            }
        }
    }
}

// ---- search -----------------------------------------------------------------------

pub struct Expired;

#[derive(Clone, Copy, Default)]
/// A search's budget: positions, and a time on `crate::now_ms`'s clock (which works in
/// a browser too).
pub struct Limits { pub nodes: Option<u64>, pub deadline: Option<f64> }

type Key = (u8, u8);
#[inline] fn key_of(m: &Move) -> Key { (m.from, m.to) }

struct Ctx<'a> {
    prof: &'a Profile,
    tt: &'a mut Table,
    history_keys: &'a HashSet<String>,
    generation: u32,
    limits: Limits,
    nodes: u64, qnodes: u64, tt_hits: u64, cutoffs: u64, seldepth: i32,
    killers: Vec<[Option<Key>; 2]>,
    /// History scores, indexed by `hist_index` (side, from, to).
    history: Vec<i32>,
    /// (identity before the move, whether the move was reversible), root first.
    line: Vec<(u64, bool)>,
}

impl Ctx<'_> {
    fn tick(&mut self, ply: i32) -> Result<(), Expired> {
        self.nodes += 1;
        self.seldepth = self.seldepth.max(ply);
        if self.nodes & 255 == 0 {
            let late = self.limits.deadline.map(|d| crate::now_ms() >= d).unwrap_or(false);
            let spent = self.limits.nodes.map(|n| self.nodes >= n).unwrap_or(false);
            if late || spent { return Err(Expired) }
        }
        Ok(())
    }

    fn is_repetition(&self, p: &Position, hash: u64) -> bool {
        let mut i = self.line.len() as isize - 1;
        while i >= 0 && self.line[i as usize].1 {
            if self.line[i as usize].0 == hash { return true }
            i -= 1;
        }
        if i < 0 && !self.line.is_empty() { return self.history_keys.contains(&p.repetition_key()) }
        false
    }
}

fn is_reversible(p: &Position, m: &Move) -> bool {
    let piece = p.sq[m.from as usize];
    piece != EMPTY && piece & MOVED != 0 && kind_of(piece) != PAWN && p.sq[m.to as usize] == EMPTY
        && !(m.capture || m.ep || m.castle)
}

/// A capture whose capturing piece can't be taken back where it lands: it is gone or
/// elsewhere afterwards (an explosion, poison, USA's in-place capture), or no enemy piece
/// can capture on that square (by the game's own rules, so USA's tanks and India's
/// knights count their two-attacker rule). Explosions and poison are already applied.
fn safe_capture(p: &Position, m: &Move) -> bool {
    let after = child(p, *m);
    if after.over.is_some() { return true }
    let to = m.to as usize;
    let mover = p.sq[m.from as usize];
    let stayed = after.sq[to] != EMPTY && color_of(after.sq[to]) == color_of(mover);
    !stayed || after.attackers(to, !p.black_to_move, 1) == 0
}

fn is_quiet(p: &Position, m: &Move) -> bool { !(m.capture || m.ep || m.castle || p.sq[m.to as usize] != EMPTY) }

fn can_pass(p: &Position) -> bool {
    let black = p.black_to_move;
    p.sq.iter().any(|&x| x != EMPTY && color_of(x) == black && kind_of(x) != PAWN && kind_of(x) != KING)
}

fn to_tt(score: i32, ply: i32) -> i32 { if score >= MATE_BOUND { score + ply } else if score <= -MATE_BOUND { score - ply } else { score } }
fn from_tt(score: i32, ply: i32) -> i32 { if score >= MATE_BOUND { score - ply } else if score <= -MATE_BOUND { score + ply } else { score } }

/// `_ordered`: highest priority first; a stable sort, so ties keep generation order.
#[inline] fn hist_index(white: bool, from: u8, to: u8) -> usize { ((white as usize) << 12) | ((from as usize) << 6) | to as usize }

fn ordered(p: &Position, moves: &mut Vec<Move>, tt_best: Option<Key>, killers: Option<&[Option<Key>; 2]>,
           history: Option<&[i32]>) {
    let white = !p.black_to_move;
    let priority = |m: &Move| -> i32 {
        let key = key_of(m);
        if tt_best == Some(key) { return 1_000_000 }
        let (attacker, victim) = (p.sq[m.from as usize], p.sq[m.to as usize]);
        let mut score = 0;
        if attacker != EMPTY && victim != EMPTY {
            score += 20_000 + PIECE_VALUE[kind_of(victim) as usize] * 12 - PIECE_VALUE[kind_of(attacker) as usize];
        }
        if m.castle { score += 700 }
        if score < 17_000 {
            if let Some(k) = killers.filter(|k| k.contains(&Some(key))) {
                score += if k[0] == Some(key) { 16_000 } else { 15_000 };
            } else if let Some(h) = history {
                score += h[hist_index(white, m.from, m.to)].min(14_000);
            }
        }
        score
    };
    // A stable insertion sort, highest first, without allocating: move lists are short.
    let n = moves.len();
    if n > 256 {
        let mut keyed: Vec<(i32, Move)> = moves.iter().map(|m| (priority(m), *m)).collect();
        keyed.sort_by_key(|(k, _)| std::cmp::Reverse(*k));
        moves.clear();
        moves.extend(keyed.into_iter().map(|(_, m)| m));
        return;
    }
    let mut keys = [0i32; 256];
    for i in 0..n {
        let (k, m) = (priority(&moves[i]), moves[i]);
        let mut j = i;
        while j > 0 && keys[j - 1] < k { keys[j] = keys[j - 1]; moves[j] = moves[j - 1]; j -= 1 }
        keys[j] = k; moves[j] = m;
    }
}

type Scored = Result<(i32, Vec<Move>), Expired>;

fn child(p: &Position, m: Move) -> Position { let mut c = *p; c.make(m); c }

/// `_ordered(position, moves)`: best first, without table, killer or history hints.
pub fn order(p: &Position, moves: &mut Vec<Move>) { ordered(p, moves, None, None, None) }

fn quiescence(ctx: &mut Ctx, p: &Position, mut alpha: i32, mut beta: i32, ply: i32, qply: i32) -> Scored {
    ctx.tick(ply)?;
    ctx.qnodes += 1;
    if p.over.is_some() { return Ok((terminal_score(p, ctx.prof, ply), vec![])) }
    let stand = evaluate(p, ctx.prof);
    let maximizing = !p.black_to_move;
    if maximizing {
        if stand >= beta { return Ok((stand, vec![])) }
        alpha = alpha.max(stand);
    } else {
        if stand <= alpha { return Ok((stand, vec![])) }
        beta = beta.min(stand);
    }
    if qply >= MAX_QPLY { return Ok((stand, vec![])) }
    let mut noisy = Vec::with_capacity(48);
    p.moves(&mut noisy);
    let play = ctx.prof.prunes();
    noisy.retain(|m| {
        if !(m.capture || m.ep) { return false }
        let (attacker, victim) = (p.sq[m.from as usize], p.sq[m.to as usize]);
        m.ep || (attacker != EMPTY && victim != EMPTY && (kind_of(victim) == KING
            || PIECE_VALUE[kind_of(victim) as usize] + 100 >= PIECE_VALUE[kind_of(attacker) as usize]
            || (play && safe_capture(p, m))))
    });
    ordered(p, &mut noisy, None, None, None);
    noisy.truncate(8);
    let (mut best_score, mut best_line) = (stand, vec![]);
    for m in noisy {
        let (score, line) = quiescence(ctx, &child(p, m), alpha, beta, ply + 1, qply + 1)?;
        if (maximizing && score > best_score) || (!maximizing && score < best_score) {
            best_score = score;
            best_line = std::iter::once(m).chain(line).collect();
        }
        if maximizing { alpha = alpha.max(best_score) } else { beta = beta.min(best_score) }
        if alpha >= beta { ctx.cutoffs += 1; break }
    }
    Ok((best_score, best_line))
}

/// Search the child after `m`, with the move on the line for repetition checks.
fn search_child(ctx: &mut Ctx, p: &Position, hash: u64, m: Move, depth: i32, alpha: i32, beta: i32, ply: i32) -> Scored {
    ctx.line.push((hash, is_reversible(p, &m)));
    let result = search(ctx, &child(p, m), depth, alpha, beta, ply, true);
    ctx.line.pop();
    result
}

fn search(ctx: &mut Ctx, p: &Position, depth: i32, mut alpha: i32, mut beta: i32, ply: i32, allow_null: bool) -> Scored {
    ctx.tick(ply)?;
    if p.over.is_some() { return Ok((terminal_score(p, ctx.prof, ply), vec![])) }
    let hash = p.key();
    if ply > 0 && ctx.is_repetition(p, hash) { return Ok((0, vec![])) }
    if depth <= 0 || ply >= MAX_PLY { return quiescence(ctx, p, alpha, beta, ply, 0) }
    let (original_alpha, original_beta) = (alpha, beta);
    let entry = ctx.tt.get(hash);
    if let Some(e) = entry.filter(|e| e.depth >= depth) {
        ctx.tt_hits += 1;
        let stored = from_tt(e.score, ply);
        match e.bound {
            Bound::Exact => return Ok((stored, vec![])),
            Bound::Lower => alpha = alpha.max(stored),
            Bound::Upper => beta = beta.min(stored),
        }
        if alpha >= beta { return Ok((stored, vec![])) }
    }
    let maximizing = !p.black_to_move;
    let in_line = beta - alpha > 1;
    let mut stat_cache: Option<i32> = None;
    let mut stat_of = |ctx: &Ctx| *stat_cache.get_or_insert_with(|| evaluate(p, ctx.prof));
    let mut danger_cache: Option<bool> = None;
    // The royal piece attacked (or gone): never prune then, as taking it ends the game.
    let mut danger_of = || *danger_cache.get_or_insert_with(|| king_square(p, p.black_to_move)
        .map(|k| p.attackers(k, !p.black_to_move, 1) > 0).unwrap_or(true));
    let prunable = ctx.prof.prunes() && !in_line && ply > 0 && depth <= 3 && -MATE_BOUND < alpha && beta < MATE_BOUND;
    if prunable {
        let stat = stat_of(ctx);
        let margin = REVERSE_FUTILITY * depth;
        if ((maximizing && stat - margin >= beta) || (!maximizing && stat + margin <= alpha)) && !danger_of() {
            return Ok((stat, vec![]));
        }
    }

    if allow_null && ply > 0 && depth >= 3 && -MATE_BOUND < alpha && beta < MATE_BOUND && can_pass(p) {
        let stat = evaluate(p, ctx.prof);
        if if maximizing { stat >= beta } else { stat <= alpha } {
            let reduction = if depth >= 6 { 3 } else { 2 };
            let mut passed = *p;
            passed.ep = None;
            passed.black_to_move = !p.black_to_move;
            ctx.line.push((hash, false));
            let result = if maximizing {
                search(ctx, &passed, depth - 1 - reduction, beta - 1, beta, ply + 1, false)
            } else {
                search(ctx, &passed, depth - 1 - reduction, alpha, alpha + 1, ply + 1, false)
            };
            ctx.line.pop();
            let (score, _) = result?;
            if maximizing && score >= beta { return Ok((beta, vec![])) }
            if !maximizing && score <= alpha { return Ok((alpha, vec![])) }
        }
    }

    let killers = ctx.killers[ply as usize];
    let mut moves = Vec::with_capacity(48);
    p.moves(&mut moves);
    ordered(p, &mut moves, entry.and_then(|e| e.best), Some(&killers), Some(&ctx.history[..]));
    if moves.is_empty() { return Ok((0, vec![])) }   // no legal moves: a draw
    let mut best = if maximizing { -INF } else { INF };
    let (mut best_move, mut best_line): (Option<Move>, Vec<Move>) = (None, vec![]);
    for (index, &m) in moves.iter().enumerate() {
        let quiet = is_quiet(p, &m);
        if prunable && index > 0 && quiet && !killers.contains(&Some(key_of(&m))) {
            let stat = stat_of(ctx);
            let hopeless = if maximizing { stat + FUTILITY * depth <= alpha } else { stat - FUTILITY * depth >= beta };
            if (hopeless || index >= LATE_MOVES[depth as usize]) && !danger_of() { continue }
        }
        let (score, line) = if index == 0 {
            search_child(ctx, p, hash, m, depth - 1, alpha, beta, ply + 1)?
        } else {
            let mut reduction = 0;
            if depth >= 3 && index >= 3 && quiet && !killers.contains(&Some(key_of(&m))) {
                reduction = if index < 8 || depth < 5 { 1 } else { 2 };
            }
            let (a, b) = if maximizing { (alpha, alpha + 1) } else { (beta - 1, beta) };
            let (mut score, mut line) = search_child(ctx, p, hash, m, depth - 1 - reduction, a, b, ply + 1)?;
            let improves = if maximizing { score > alpha } else { score < beta };
            let beyond = if maximizing { score >= beta } else { score <= alpha };
            if improves && (reduction > 0 || !beyond) {
                (score, line) = search_child(ctx, p, hash, m, depth - 1, alpha, beta, ply + 1)?;
            }
            (score, line)
        };
        if (maximizing && score > best) || (!maximizing && score < best) {
            best = score;
            best_move = Some(m);
            best_line = std::iter::once(m).chain(line).collect();
        }
        if maximizing { alpha = alpha.max(best) } else { beta = beta.min(best) }
        if alpha >= beta {
            ctx.cutoffs += 1;
            if quiet {
                let key = key_of(&m);
                let k = &mut ctx.killers[ply as usize];
                if Some(key) != k[0] { k[1] = k[0]; k[0] = Some(key) }
                ctx.history[hist_index(maximizing, key.0, key.1)] += depth * depth;
            }
            break;
        }
    }
    let bound = if best <= original_alpha { Bound::Upper } else if best >= original_beta { Bound::Lower } else { Bound::Exact };
    let generation = ctx.generation;
    ctx.tt.put(Entry { key: hash, depth, score: to_tt(best, ply), bound, best: best_move.map(|m| key_of(&m)), generation });
    Ok((best, best_line))
}

/// The result of `analyze`, matching the fields of Python's analyze_position.
#[derive(Debug, Clone)]
pub struct Analysis {
    pub completed_depth: i32,
    pub score: i32,
    /// The top lines: score and principal variation (the first move is the root move).
    pub lines: Vec<(i32, Vec<Move>)>,
    /// Exactly scored root moves.
    pub root_scores: Vec<(Move, i32)>,
    pub nodes: u64, pub qnodes: u64, pub tt_hits: u64, pub cutoffs: u64, pub seldepth: i32,
}

fn root_window(scored: &[(i32, Move, Vec<Move>, bool)], line_count: usize, maximizing: bool) -> (i32, i32) {
    let mut exact: Vec<i32> = scored.iter().filter(|s| s.3).map(|s| s.0).collect();
    if exact.len() < line_count { return (-INF, INF) }
    exact.sort();
    if maximizing { exact.reverse() }
    let kth = exact[line_count - 1];
    if maximizing { (kth, INF) } else { (-INF, kth) }
}

/// Iterative-deepening MultiPV analysis (`analyze_position`); only completed iterations count.
pub fn analyze(p: &Position, prof: &Profile, tt: &mut Table, history_keys: &HashSet<String>, max_depth: i32,
               multipv: usize, exact_roots: bool, limits: Limits) -> Analysis {
    let requested = max_depth.clamp(1, MAX_DEPTH);
    let line_count = multipv.clamp(1, 5);
    let generation = tt.new_search();
    let mut ctx = Ctx { prof, tt, history_keys, generation, limits, nodes: 0, qnodes: 0, tt_hits: 0, cutoffs: 0,
                        seldepth: 0, killers: vec![[None; 2]; MAX_PLY as usize + 1], history: vec![0; 1 << 13], line: vec![] };
    let mut roots = Vec::new();
    p.moves(&mut roots);
    let maximizing = !p.black_to_move;
    let hash = p.key();
    let mut order = roots.clone();
    ordered(p, &mut order, ctx.tt.get(hash).and_then(|e| e.best), None, None);
    let mut completed_depth = 0;
    let mut completed: Vec<(i32, Move, Vec<Move>)> = vec![];
    let mut completed_all: Vec<(i32, Move, Vec<Move>, bool)> = vec![];
    // One line, not every root move exact: the first move searched in a window around the
    // last score (widened if it falls outside), the others only tested against the best
    // so far and searched in full when they beat it.
    let single = line_count == 1 && !exact_roots && prof.prunes();
    'deepening: for depth in 1..=requested {
        let mut iteration: Vec<(i32, Move, Vec<Move>, bool)> = vec![];
        for (index, &m) in order.iter().enumerate() {
            let result = if !single {
                let (alpha, beta) = if exact_roots { (-INF, INF) } else { root_window(&iteration, line_count, maximizing) };
                search_child(&mut ctx, p, hash, m, depth - 1, alpha, beta, 1).map(|r| (r, alpha, beta))
            } else if index == 0 {
                let last = completed.first().map(|c| c.0).filter(|s| s.abs() < MATE_BOUND);
                let (alpha, beta) = match last { Some(s) if depth >= 4 => (s - ASPIRATION, s + ASPIRATION), _ => (-INF, INF) };
                match search_child(&mut ctx, p, hash, m, depth - 1, alpha, beta, 1) {
                    Ok((score, _)) if score <= alpha || score >= beta =>
                        search_child(&mut ctx, p, hash, m, depth - 1, -INF, INF, 1).map(|r| (r, -INF, INF)),
                    other => other.map(|r| (r, alpha, beta)),
                }
            } else {
                let best = iteration[0].0;
                let (a, b) = if maximizing { (best, best + 1) } else { (best - 1, best) };
                match search_child(&mut ctx, p, hash, m, depth - 1, a, b, 1) {
                    Ok((score, _)) if (maximizing && score > best) || (!maximizing && score < best) => {
                        let (alpha, beta) = if maximizing { (best, INF) } else { (-INF, best) };
                        search_child(&mut ctx, p, hash, m, depth - 1, alpha, beta, 1).map(|r| (r, alpha, beta))
                    }
                    other => other.map(|r| (r, a, b)),
                }
            };
            match result {
                Ok(((score, line), alpha, beta)) => {
                    iteration.push((score, m, std::iter::once(m).chain(line).collect(), alpha < score && score < beta));
                    if single && index > 0 && ((maximizing && score > iteration[0].0) || (!maximizing && score < iteration[0].0)) {
                        let last = iteration.pop().unwrap();
                        iteration.insert(0, last);
                    }
                }
                Err(Expired) => break 'deepening,
            }
        }
        // Exact scores first among equals (a stable sort, best first).
        iteration.sort_by_key(|s| std::cmp::Reverse((if maximizing { s.0 } else { -s.0 }, s.3)));
        completed_depth = depth;
        completed = iteration.iter().take(line_count).map(|s| (s.0, s.1, s.2.clone())).collect();
        order = iteration.iter().map(|s| s.1).collect();
        completed_all = iteration;
    }
    if completed.is_empty() {
        let mut fallback = roots.clone();
        ordered(p, &mut fallback, None, None, None);
        for &m in fallback.iter().take(line_count) {
            completed.push((evaluate(&child(p, m), prof), m, vec![m]));
        }
    }
    let score = completed.first().map(|c| c.0).unwrap_or_else(|| evaluate(p, prof));
    let root_scores = if !completed_all.is_empty() {
        completed_all.iter().filter(|s| s.3).map(|s| (s.1, s.0)).collect()
    } else {
        completed.iter().map(|s| (s.1, s.0)).collect()
    };
    Analysis {
        completed_depth, score, lines: completed.into_iter().map(|(s, _, line)| (s, line)).collect(), root_scores,
        nodes: ctx.nodes, qnodes: ctx.qnodes, tt_hits: ctx.tt_hits, cutoffs: ctx.cutoffs, seldepth: ctx.seldepth,
    }
}

/// Unused piece kinds kept for completeness of the table layout.
#[allow(dead_code)]
const _KINDS: [u8; 6] = [PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING];
