//! Prototype of the World Chess search core for three countries: Normal, the UK and
//! Germany. It follows the Python engine's rules exactly (backend/app/models), so the
//! two can be checked against each other move for move.
//!
//! Squares are `rank * 8 + file`, as in the Python search. There is no check: a game
//! ends when a side's king is gone.

pub const EMPTY: u8 = 0;
pub const PAWN: u8 = 1;
pub const KNIGHT: u8 = 2;
pub const BISHOP: u8 = 3;
pub const ROOK: u8 = 4;
pub const QUEEN: u8 = 5;
pub const KING: u8 = 6;
const KIND: u8 = 7;
const BLACK: u8 = 8;
const MOVED: u8 = 16;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Country { Normal, Uk, Germany }

impl Country {
    pub fn parse(s: &str) -> Option<Country> {
        match s { "NORMAL" => Some(Country::Normal), "UK" => Some(Country::Uk),
                  "GERMANY" => Some(Country::Germany), _ => None }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Move { pub from: u8, pub to: u8, pub capture: bool, pub ep: bool, pub castle: bool }

impl Move {
    fn new(from: usize, to: usize, capture: bool) -> Move {
        Move { from: from as u8, to: to as u8, capture, ep: false, castle: false }
    }
    pub fn uci(&self) -> String {
        let sq = |s: u8| format!("{}{}", (b'a' + s % 8) as char, s / 8 + 1);
        format!("{}{}", sq(self.from), sq(self.to))
    }
}

#[derive(Clone, Copy)]
pub struct Position {
    pub sq: [u8; 64],
    pub black_to_move: bool,
    pub ep: Option<u8>,
    pub countries: [Country; 2],
    /// None while the game goes on; Some(Some(black?)) for a winner.
    pub over: Option<Option<bool>>,
}

#[inline] fn color_of(p: u8) -> bool { p & BLACK != 0 }
#[inline] fn kind_of(p: u8) -> u8 { p & KIND }

const KNIGHT_OFF: [(i8, i8); 8] = [(-2, -1), (-2, 1), (-1, -2), (-1, 2), (1, -2), (1, 2), (2, -1), (2, 1)];
const KING_OFF: [(i8, i8); 8] = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)];
const STRAIGHT: [(i8, i8); 4] = [(0, 1), (0, -1), (1, 0), (-1, 0)];
const DIAGONAL: [(i8, i8); 4] = [(1, 1), (1, -1), (-1, 1), (-1, -1)];

impl Position {
    /// `<64 pieces>/<64 moved flags>/<w|b>/<ep square or ->/<white country>/<black country>`
    pub fn parse(text: &str) -> Option<Position> {
        let parts: Vec<&str> = text.trim().split('/').collect();
        if parts.len() != 6 || parts[0].len() != 64 || parts[1].len() != 64 { return None; }
        let mut sq = [EMPTY; 64];
        for (i, (c, m)) in parts[0].bytes().zip(parts[1].bytes()).enumerate() {
            let kind = match c.to_ascii_lowercase() {
                b'p' => PAWN, b'n' => KNIGHT, b'b' => BISHOP, b'r' => ROOK, b'q' => QUEEN, b'k' => KING,
                _ => EMPTY,
            };
            if kind != EMPTY {
                sq[i] = kind | if c.is_ascii_lowercase() { BLACK } else { 0 } | if m == b'1' { MOVED } else { 0 };
            }
        }
        Some(Position {
            sq, black_to_move: parts[2] == "b",
            ep: parts[3].parse().ok(),
            countries: [Country::parse(parts[4])?, Country::parse(parts[5])?],
            over: None,
        })
    }

    fn country(&self, black: bool) -> Country { self.countries[black as usize] }

    // ---- move generation (board.py, rules.py) -------------------------------------

    fn step(&self, out: &mut Vec<Move>, from: usize, black: bool, offsets: &[(i8, i8)]) {
        let (f, r) = ((from % 8) as i8, (from / 8) as i8);
        for &(df, dr) in offsets {
            let (nf, nr) = (f + df, r + dr);
            if (0..8).contains(&nf) && (0..8).contains(&nr) {
                let to = (nr * 8 + nf) as usize;
                let t = self.sq[to];
                if t == EMPTY { out.push(Move::new(from, to, false)) }
                else if color_of(t) != black { out.push(Move::new(from, to, true)) }
            }
        }
    }

    fn slide(&self, out: &mut Vec<Move>, from: usize, black: bool, dirs: &[(i8, i8)]) {
        let (f, r) = ((from % 8) as i8, (from / 8) as i8);
        for &(df, dr) in dirs {
            let (mut nf, mut nr) = (f + df, r + dr);
            while (0..8).contains(&nf) && (0..8).contains(&nr) {
                let to = (nr * 8 + nf) as usize;
                let t = self.sq[to];
                if t != EMPTY {
                    if color_of(t) != black { out.push(Move::new(from, to, true)) }
                    break;
                }
                out.push(Move::new(from, to, false));
                nf += df; nr += dr;
            }
        }
    }

    fn pawn(&self, out: &mut Vec<Move>, from: usize, black: bool) {
        let (f, r) = ((from % 8) as i8, (from / 8) as i8);
        let dir: i8 = if black { -1 } else { 1 };
        let start = if black { 6 } else { 1 };
        let ahead = r + dir;
        if (0..8).contains(&ahead) && self.sq[(ahead * 8 + f) as usize] == EMPTY {
            out.push(Move::new(from, (ahead * 8 + f) as usize, false));
            if r == start {
                let double = r + 2 * dir;
                if !(0..8).contains(&double) || self.sq[(double * 8 + f) as usize] == EMPTY {
                    out.push(Move::new(from, (double * 8 + f) as usize, false));
                }
            }
        }
        if (0..8).contains(&ahead) {
            for nf in [f - 1, f + 1] {
                if (0..8).contains(&nf) {
                    let t = self.sq[(ahead * 8 + nf) as usize];
                    if t != EMPTY && color_of(t) != black { out.push(Move::new(from, (ahead * 8 + nf) as usize, true)) }
                }
            }
        }
        if let Some(ep) = self.ep {
            let (ef, er) = ((ep % 8) as i8, (ep / 8) as i8);
            if er == ahead && (ef - f).abs() == 1 {
                out.push(Move { from: from as u8, to: ep, capture: true, ep: true, castle: false });
            }
        }
    }

    /// board._can_attack: standard moves only, a pawn's pushes included.
    fn can_attack(&self, from: usize, target: usize) -> bool {
        let p = self.sq[from];
        let black = color_of(p);
        let (pf, pr) = ((from % 8) as i8, (from / 8) as i8);
        let (tf, tr) = ((target % 8) as i8, (target / 8) as i8);
        let (df, dr) = (tf - pf, tr - pr);
        if df == 0 && dr == 0 { return false }
        let t = self.sq[target];
        let enemy_or_empty = t == EMPTY || color_of(t) != black;
        match kind_of(p) {
            PAWN => {
                let dir: i8 = if black { -1 } else { 1 };
                if df == 0 {
                    if t != EMPTY { return false }
                    if dr == dir { return true }
                    let start = if black { 6 } else { 1 };
                    return dr == 2 * dir && pr == start && self.sq[((pr + dir) * 8 + pf) as usize] == EMPTY;
                }
                if df.abs() == 1 && dr == dir {
                    if t != EMPTY && color_of(t) != black { return true }
                    return self.ep == Some(target as u8);
                }
                false
            }
            KNIGHT => enemy_or_empty && ((df.abs() == 1 && dr.abs() == 2) || (df.abs() == 2 && dr.abs() == 1)),
            KING => enemy_or_empty && df.abs() <= 1 && dr.abs() <= 1,
            kind => {
                let straight = df == 0 || dr == 0;
                let diagonal = df.abs() == dr.abs();
                let ok = match kind { ROOK => straight, BISHOP => diagonal, QUEEN => straight || diagonal, _ => false };
                if !ok || !enemy_or_empty { return false }
                let (sf, sr) = (df.signum(), dr.signum());
                let (mut f, mut r) = (pf + sf, pr + sr);
                while f != tf || r != tr {
                    if self.sq[(r * 8 + f) as usize] != EMPTY { return false }
                    f += sf; r += sr;
                }
                true
            }
        }
    }

    fn attacked(&self, target: usize, by_black: bool) -> bool {
        (0..64).any(|s| self.sq[s] != EMPTY && color_of(self.sq[s]) == by_black && self.can_attack(s, target))
    }

    fn castling(&self, out: &mut Vec<Move>, from: usize, black: bool) {
        if self.sq[from] & MOVED != 0 { return }
        let rank = from / 8;
        let at = |file: usize| self.sq[rank * 8 + file];
        let own_rook = |p: u8| kind_of(p) == ROOK && color_of(p) == black && p & MOVED == 0;
        let safe = |files: &[usize]| files.iter().all(|&f| !self.attacked(rank * 8 + f, !black));
        if own_rook(at(7)) && at(5) == EMPTY && at(6) == EMPTY && safe(&[4, 5, 6]) {
            out.push(Move { from: from as u8, to: (rank * 8 + 6) as u8, capture: false, ep: false, castle: true });
        }
        if own_rook(at(0)) && at(1) == EMPTY && at(2) == EMPTY && at(3) == EMPTY && safe(&[4, 3, 2]) {
            out.push(Move { from: from as u8, to: (rank * 8 + 2) as u8, capture: false, ep: false, castle: true });
        }
    }

    pub fn moves(&self, out: &mut Vec<Move>) {
        out.clear();
        if self.over.is_some() { return }
        let black = self.black_to_move;
        let uk = self.country(black) == Country::Uk;
        for s in 0..64 {
            let p = self.sq[s];
            if p == EMPTY || color_of(p) != black { continue }
            match kind_of(p) {
                PAWN => {
                    self.pawn(out, s, black);
                    if uk {   // UK pawns also capture straight ahead
                        let ahead = s as i32 + if black { -8 } else { 8 };
                        if (0..64).contains(&ahead) {
                            let t = self.sq[ahead as usize];
                            if t != EMPTY && color_of(t) != black { out.push(Move::new(s, ahead as usize, true)) }
                        }
                    }
                }
                KNIGHT => self.step(out, s, black, &KNIGHT_OFF),
                BISHOP => self.slide(out, s, black, &DIAGONAL),
                ROOK => self.slide(out, s, black, &STRAIGHT),
                QUEEN => { self.slide(out, s, black, &STRAIGHT); self.slide(out, s, black, &DIAGONAL) }
                KING if uk => {   // the UK king slides like a queen and can still castle
                    self.slide(out, s, black, &STRAIGHT); self.slide(out, s, black, &DIAGONAL);
                    self.castling(out, s, black);
                }
                KING => { self.step(out, s, black, &KING_OFF); self.castling(out, s, black) }
                _ => {}
            }
        }
    }

    // ---- making a move (rules.apply_move, analysis_engine._apply_search_move) ------

    pub fn make(&mut self, m: Move) {
        let black = self.black_to_move;
        let (from, to) = (m.from as usize, m.to as usize);
        let piece = self.sq[from];
        if self.country(black) == Country::Germany && kind_of(piece) == KNIGHT && m.capture {
            // The knight is spent and every enemy piece in the 3×3 around the target goes.
            self.sq[from] = EMPTY;
            let (tf, tr) = ((to % 8) as i8, (to / 8) as i8);
            for df in -1..=1 { for dr in -1..=1 {
                let (f, r) = (tf + df, tr + dr);
                if (0..8).contains(&f) && (0..8).contains(&r) {
                    let s = (r * 8 + f) as usize;
                    if self.sq[s] != EMPTY && color_of(self.sq[s]) != black { self.sq[s] = EMPTY }
                }
            }}
        } else {
            self.sq[from] = EMPTY;
            if m.ep { self.sq[(from / 8) * 8 + to % 8] = EMPTY }
            let mut moved = piece | MOVED;
            let last = if black { 0 } else { 7 };
            if kind_of(piece) == PAWN && to / 8 == last { moved = (moved & !KIND) | QUEEN }
            self.sq[to] = moved;
            if m.castle {
                let rank = from / 8;
                let (rf, rt) = if to % 8 > from % 8 { (7, 5) } else { (0, 3) };
                let rook = self.sq[rank * 8 + rf];
                if rook != EMPTY { self.sq[rank * 8 + rf] = EMPTY; self.sq[rank * 8 + rt] = rook | MOVED }
            }
        }
        self.ep = None;
        let landed = self.sq[to];
        if kind_of(landed) == PAWN && (to as i32 / 8 - from as i32 / 8).abs() == 2 {
            self.ep = Some(((to / 8 + from / 8) / 2 * 8 + to % 8) as u8);
        }
        let has_king = |b: bool| self.sq.iter().any(|&p| kind_of(p) == KING && color_of(p) == b && p != EMPTY);
        if !has_king(!black) { self.over = Some(Some(black)) }
        else if !has_king(black) { self.over = Some(Some(!black)) }
        else { self.black_to_move = !black }
    }

    pub fn perft(&self, depth: u32) -> u64 {
        if depth == 0 || self.over.is_some() { return 1 }
        let mut moves = Vec::with_capacity(64);
        self.moves(&mut moves);
        let mut n = 0;
        for &m in &moves { let mut next = *self; next.make(m); n += next.perft(depth - 1) }
        n
    }

    pub fn hash(&self) -> u64 {
        let mut h: u64 = 0xcbf29ce484222325 ^ (self.black_to_move as u64) ^ ((self.ep.unwrap_or(64) as u64) << 8);
        for (i, &p) in self.sq.iter().enumerate() {
            if p != EMPTY { h ^= ((p as u64) << 6 | i as u64).wrapping_mul(0x9E3779B97F4A7C15).rotate_left((i as u32 * 7) % 64) }
        }
        h.wrapping_mul(0x100000001b3)
    }
}

// ---- search ----------------------------------------------------------------------

pub const MATE: i32 = 100_000;
const VALUE: [i32; 7] = [0, 100, 320, 335, 510, 930, 0];

fn evaluate(p: &Position) -> i32 {
    let mut score = 0;
    for (s, &x) in p.sq.iter().enumerate() {
        if x == EMPTY { continue }
        let (f, r) = ((s % 8) as i32, (s / 8) as i32);
        let centre = 6 - ((2 * f - 7).abs() + (2 * r - 7).abs()) / 2;
        let v = VALUE[kind_of(x) as usize] + if kind_of(x) == KING { 0 } else { 3 * centre };
        score += if color_of(x) { -v } else { v };
    }
    if p.black_to_move { -score } else { score }
}

#[derive(Clone, Copy, Default)]
struct Entry { key: u64, depth: i8, score: i32, flag: u8, best: u16 }

pub struct Searcher { tt: Vec<Entry>, pub nodes: u64 }

impl Searcher {
    pub fn new() -> Searcher { Searcher { tt: vec![Entry::default(); 1 << 20], nodes: 0 } }

    fn order(p: &Position, moves: &mut Vec<Move>, best: u16) {
        moves.sort_by_key(|m| {
            if ((m.from as u16) << 8 | m.to as u16) == best { return -1_000_000 }
            if m.capture { -(10 * VALUE[kind_of(p.sq[m.to as usize]) as usize] - VALUE[kind_of(p.sq[m.from as usize]) as usize]) - 1000 } else { 0 }
        });
    }

    fn quiesce(&mut self, p: &Position, mut alpha: i32, beta: i32, ply: i32) -> i32 {
        self.nodes += 1;
        if let Some(w) = p.over { return match w { Some(b) if b == p.black_to_move => MATE - ply, Some(_) => -(MATE - ply), None => 0 } }
        let stand = evaluate(p);
        if stand >= beta { return stand }
        if stand > alpha { alpha = stand }
        let mut moves = Vec::with_capacity(48);
        p.moves(&mut moves);
        moves.retain(|m| m.capture);
        Self::order(p, &mut moves, 0);
        for m in moves {
            let mut n = *p; n.make(m);
            let s = -self.quiesce(&n, -beta, -alpha, ply + 1);
            if s >= beta { return s }
            if s > alpha { alpha = s }
        }
        alpha
    }

    fn search(&mut self, p: &Position, depth: i32, mut alpha: i32, beta: i32, ply: i32) -> i32 {
        if let Some(w) = p.over {
            self.nodes += 1;
            // after the move the side to move did not switch, so the winner is "us" only if it is the mover
            return match w { Some(b) if b == p.black_to_move => MATE - ply, Some(_) => -(MATE - ply), None => 0 };
        }
        if depth <= 0 { return self.quiesce(p, alpha, beta, ply) }
        self.nodes += 1;
        let key = p.hash();
        let slot = (key as usize) & (self.tt.len() - 1);
        let e = self.tt[slot];
        let mut best_move = 0u16;
        if e.key == key {
            best_move = e.best;
            if e.depth as i32 >= depth {
                if e.flag == 0 || (e.flag == 1 && e.score >= beta) || (e.flag == 2 && e.score <= alpha) { return e.score }
            }
        }
        let mut moves = Vec::with_capacity(48);
        p.moves(&mut moves);
        if moves.is_empty() { return 0 }
        Self::order(p, &mut moves, best_move);
        let start_alpha = alpha;
        let mut best = -MATE * 2;
        for m in moves {
            let mut n = *p; n.make(m);
            let s = -self.search(&n, depth - 1, -beta, -alpha, ply + 1);
            if s > best { best = s; best_move = (m.from as u16) << 8 | m.to as u16 }
            if s > alpha { alpha = s }
            if alpha >= beta { break }
        }
        let flag = if best >= beta { 1 } else if best <= start_alpha { 2 } else { 0 };
        self.tt[slot] = Entry { key, depth: depth as i8, score: best, flag, best: best_move };
        best
    }

    /// Iterative deepening to `depth`; returns (best move, score from the mover's side).
    pub fn best(&mut self, p: &Position, depth: i32) -> (Option<Move>, i32) {
        let mut moves = Vec::new();
        p.moves(&mut moves);
        let mut result = (None, 0);
        for d in 1..=depth {
            let (mut alpha, beta) = (-MATE * 2, MATE * 2);
            let mut best = None;
            let key = p.hash();
            let e = self.tt[(key as usize) & (self.tt.len() - 1)];
            Self::order(p, &mut moves, if e.key == key { e.best } else { 0 });
            for &m in &moves {
                let mut n = *p; n.make(m);
                let s = -self.search(&n, d - 1, -beta, -alpha, 1);
                if s > alpha || best.is_none() { alpha = alpha.max(s); best = Some(m) }
            }
            if let Some(m) = best {
                let slot = (key as usize) & (self.tt.len() - 1);
                self.tt[slot] = Entry { key, depth: d as i8, score: alpha, flag: 0, best: (m.from as u16) << 8 | m.to as u16 };
            }
            result = (best, alpha);
        }
        result
    }
}
