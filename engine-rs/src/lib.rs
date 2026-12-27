//! The World Chess search core in Rust: every country's moves and move effects,
//! following the Python engine (backend/app/models) exactly, so the two can be checked
//! against each other move for move (tools/compare.py).
//!
//! Squares are `rank * 8 + file`, as in the Python search. There is no check: a game
//! ends when a side's royal piece is gone.
//!
//! Python's rules keep references to particular piece objects (Australia's poisoned
//! pieces, Colombia's Cartel Boss), so every piece here carries an id that stays with
//! it when it moves or changes type.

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
/// Russia's nesting-doll pieces (Python: `id == "nesting_doll"`).
const DOLL: u8 = 32;

/// A boss that is set but no longer on the board, not yet noticed by Colombia's rules.
const GONE: u8 = 255;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Country {
    Normal, Usa, Uk, France, Germany, Russia, India, Vatican, Saudi, Jeff, Japan, Ndongo,
    Australia, Mexico, Colombia,
}

impl Country {
    pub fn parse(s: &str) -> Option<Country> {
        use Country::*;
        Some(match s {
            "NORMAL" => Normal, "USA" => Usa, "UK" => Uk, "FRANCE" => France, "GERMANY" => Germany,
            "RUSSIA" => Russia, "INDIA" => India, "VATICAN_CITY" => Vatican, "SAUDI_ARABIA" => Saudi,
            "JEFF" => Jeff, "JAPAN" => Japan, "NDONGO" => Ndongo, "AUSTRALIA" => Australia,
            "MEXICO" => Mexico, "COLOMBIA" => Colombia, _ => return None,
        })
    }
    pub fn name(&self) -> &'static str {
        use Country::*;
        match self {
            Normal => "NORMAL", Usa => "USA", Uk => "UK", France => "FRANCE", Germany => "GERMANY",
            Russia => "RUSSIA", India => "INDIA", Vatican => "VATICAN_CITY", Saudi => "SAUDI_ARABIA",
            Jeff => "JEFF", Japan => "JAPAN", Ndongo => "NDONGO", Australia => "AUSTRALIA",
            Mexico => "MEXICO", Colombia => "COLOMBIA",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Move { pub from: u8, pub to: u8, pub capture: bool, pub ep: bool, pub castle: bool }

impl Move {
    fn new(from: usize, to: usize, capture: bool) -> Move {
        Move { from: from as u8, to: to as u8, capture, ep: false, castle: false }
    }
    pub fn uci(&self) -> String { format!("{}{}", square_name(self.from), square_name(self.to)) }
    /// The move with its flags: `x` capture, `e` en passant, `o` castling.
    pub fn tagged(&self) -> String {
        let mut s = self.uci();
        if self.capture { s.push('x') }
        if self.ep { s.push('e') }
        if self.castle { s.push('o') }
        s
    }
}

pub fn square_name(s: u8) -> String { format!("{}{}", (b'a' + s % 8) as char, s / 8 + 1) }

#[derive(Clone, Copy, Default, Debug, PartialEq, Eq)]
pub struct Poison { pub id: u8, pub expiry: i32, pub cure_rank: u8, pub left_home: bool }

const MAX_POISON: usize = 12;

/// Each side's rule counters (rules.py instance attributes).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct SideState {
    // France
    pub move_count: i32,
    pub queen_killed_at: i32,
    pub queen_removed: bool,
    // Russia
    pub nesting_index: u8,
    pub nesting_started: bool,
    // Australia
    pub bishop_count: i32,
    pub half_move_clock: i32,
    pub poison: [Poison; MAX_POISON],
    pub poison_len: u8,
    // Colombia: the boss's id (0 none, GONE off the board), its target square
    pub boss: u8,
    pub boss_dead: bool,
    pub boss_selected: bool,
    pub target: Option<u8>,
}

impl Default for SideState {
    fn default() -> Self {
        SideState { move_count: 0, queen_killed_at: 15, queen_removed: false, nesting_index: 0,
            nesting_started: false, bishop_count: 2, half_move_clock: 0,
            poison: [Poison::default(); MAX_POISON], poison_len: 0, boss: 0, boss_dead: false,
            boss_selected: false, target: None }
    }
}

#[derive(Clone, Copy)]
pub struct Position {
    pub sq: [u8; 64],
    pub id: [u8; 64],
    pub next_id: u8,
    pub black_to_move: bool,
    pub ep: Option<u8>,
    pub countries: [Country; 2],
    pub state: [SideState; 2],
    /// None while the game goes on; Some(Some(black?)) names the winner.
    pub over: Option<Option<bool>>,
}

#[inline] fn color_of(p: u8) -> bool { p & BLACK != 0 }
#[inline] fn kind_of(p: u8) -> u8 { p & KIND }
#[inline] fn file_of(s: usize) -> i8 { (s % 8) as i8 }
#[inline] fn rank_of(s: usize) -> i8 { (s / 8) as i8 }
#[inline] fn on_board(f: i8, r: i8) -> bool { (0..8).contains(&f) && (0..8).contains(&r) }
#[inline] fn at(f: i8, r: i8) -> usize { (r as usize) * 8 + f as usize }

const KNIGHT_OFF: [(i8, i8); 8] = [(-2, -1), (-2, 1), (-1, -2), (-1, 2), (1, -2), (1, 2), (2, -1), (2, 1)];
const KING_OFF: [(i8, i8); 8] = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)];
const STRAIGHT: [(i8, i8); 4] = [(0, 1), (0, -1), (1, 0), (-1, 0)];
const DIAGONAL: [(i8, i8); 4] = [(1, 1), (1, -1), (-1, 1), (-1, -1)];
const ALL_DIRS: [(i8, i8); 8] = [(1, 1), (1, -1), (-1, 1), (-1, -1), (0, 1), (0, -1), (1, 0), (-1, 0)];
const NESTING_CHAIN: [u8; 4] = [ROOK, BISHOP, KNIGHT, PAWN];

/// Pieces removed by one move, as Python's `result["captures"]`.
struct Captures { items: [u8; 40], len: usize }
impl Captures {
    fn new() -> Self { Captures { items: [0; 40], len: 0 } }
    fn push(&mut self, p: u8) { if self.len < 40 { self.items[self.len] = p; self.len += 1 } }
}

impl Position {
    // ---- text form, shared with tools/compare.py -----------------------------------
    //
    // board|moved|dolls|side|ep|white country|black country|white state|black state
    // A side's state: move_count,queen_killed_at,queen_removed,nesting_index,
    // nesting_started,bishop_count,half_move_clock,boss,boss_dead,boss_selected,target,poison
    // where boss and target are squares, `-` for none, `x` for a boss off the board, and
    // poison is `square:expiry:cure_rank:left_home` entries joined by `;`, or `-`.

    pub fn parse(text: &str) -> Option<Position> {
        let parts: Vec<&str> = text.trim().split('|').collect();
        if parts.len() != 9 || parts[0].len() != 64 || parts[1].len() != 64 || parts[2].len() != 64 { return None }
        let mut p = Position {
            sq: [EMPTY; 64], id: [0; 64], next_id: 1, black_to_move: parts[3] == "b",
            ep: parts[4].parse().ok(),
            countries: [Country::parse(parts[5])?, Country::parse(parts[6])?],
            state: [SideState::default(); 2], over: None,
        };
        let (b, m, d) = (parts[0].as_bytes(), parts[1].as_bytes(), parts[2].as_bytes());
        for i in 0..64 {
            let kind = match b[i].to_ascii_lowercase() {
                b'p' => PAWN, b'n' => KNIGHT, b'b' => BISHOP, b'r' => ROOK, b'q' => QUEEN, b'k' => KING,
                _ => continue,
            };
            p.sq[i] = kind | if b[i].is_ascii_lowercase() { BLACK } else { 0 }
                | if m[i] == b'1' { MOVED } else { 0 } | if d[i] == b'1' { DOLL } else { 0 };
            p.id[i] = p.next_id;
            p.next_id += 1;
        }
        for side in 0..2 { p.state[side] = p.parse_state(parts[7 + side])? }
        Some(p)
    }

    fn parse_state(&self, text: &str) -> Option<SideState> {
        let f: Vec<&str> = text.split(',').collect();
        if f.len() != 12 { return None }
        let num = |s: &str| s.parse::<i32>().ok();
        let flag = |s: &str| s == "1";
        let square = |s: &str| s.parse::<u8>().ok();
        let mut st = SideState {
            move_count: num(f[0])?, queen_killed_at: num(f[1])?, queen_removed: flag(f[2]),
            nesting_index: num(f[3])? as u8, nesting_started: flag(f[4]), bishop_count: num(f[5])?,
            half_move_clock: num(f[6])?, boss: match f[7] { "-" => 0, "x" => GONE, s => self.id[square(s)? as usize] },
            boss_dead: flag(f[8]), boss_selected: flag(f[9]), target: square(f[10]),
            ..SideState::default()
        };
        if f[11] != "-" {
            for e in f[11].split(';') {
                let g: Vec<&str> = e.split(':').collect();
                if g.len() != 4 || st.poison_len as usize >= MAX_POISON { return None }
                st.poison[st.poison_len as usize] = Poison { id: self.id[square(g[0])? as usize],
                    expiry: num(g[1])?, cure_rank: num(g[2])? as u8, left_home: flag(g[3]) };
                st.poison_len += 1;
            }
        }
        Some(st)
    }

    fn square_of(&self, id: u8) -> Option<usize> {
        if id == 0 || id == GONE { return None }
        (0..64).find(|&s| self.sq[s] != EMPTY && self.id[s] == id)
    }

    pub fn encode(&self) -> String {
        let mut b = String::with_capacity(64);
        let (mut m, mut d) = (String::with_capacity(64), String::with_capacity(64));
        for &x in &self.sq {
            let c = match kind_of(x) { PAWN => 'p', KNIGHT => 'n', BISHOP => 'b', ROOK => 'r', QUEEN => 'q', KING => 'k', _ => '.' };
            b.push(if x != EMPTY && !color_of(x) { c.to_ascii_uppercase() } else { c });
            m.push(if x != EMPTY && x & MOVED != 0 { '1' } else { '0' });
            d.push(if x != EMPTY && x & DOLL != 0 { '1' } else { '0' });
        }
        let state = |st: &SideState| {
            let flag = |v: bool| if v { "1" } else { "0" };
            let boss = match st.boss { 0 => "-".to_string(), id => self.square_of(id).map(|s| s.to_string()).unwrap_or("x".into()) };
            let poison: Vec<String> = st.poison[..st.poison_len as usize].iter().filter_map(|e| {
                self.square_of(e.id).map(|s| format!("{}:{}:{}:{}", s, e.expiry, e.cure_rank, flag(e.left_home)))
            }).collect();
            format!("{},{},{},{},{},{},{},{},{},{},{},{}", st.move_count, st.queen_killed_at, flag(st.queen_removed),
                st.nesting_index, flag(st.nesting_started), st.bishop_count, st.half_move_clock, boss,
                flag(st.boss_dead), flag(st.boss_selected), st.target.map(|t| t.to_string()).unwrap_or("-".into()),
                if poison.is_empty() { "-".to_string() } else { poison.join(";") })
        };
        format!("{}|{}|{}|{}|{}|{}|{}|{}|{}", b, m, d, if self.black_to_move { "b" } else { "w" },
            self.ep.map(|e| e.to_string()).unwrap_or("-".into()), self.countries[0].name(), self.countries[1].name(),
            state(&self.state[0]), state(&self.state[1]))
    }

    #[inline] pub fn country(&self, black: bool) -> Country { self.countries[black as usize] }

    // ---- move generation (board.py, rules.py) -------------------------------------

    fn step(&self, out: &mut Vec<Move>, from: usize, black: bool, offsets: &[(i8, i8)]) {
        let (f, r) = (file_of(from), rank_of(from));
        for &(df, dr) in offsets {
            let (nf, nr) = (f + df, r + dr);
            if on_board(nf, nr) {
                let t = self.sq[at(nf, nr)];
                if t == EMPTY { out.push(Move::new(from, at(nf, nr), false)) }
                else if color_of(t) != black { out.push(Move::new(from, at(nf, nr), true)) }
            }
        }
    }

    /// Slides until blocked; `reach` caps the distance (USA tanks go 5 squares).
    fn slide(&self, out: &mut Vec<Move>, from: usize, black: bool, dirs: &[(i8, i8)], reach: i8) {
        let (f, r) = (file_of(from), rank_of(from));
        for &(df, dr) in dirs {
            let (mut nf, mut nr, mut dist) = (f + df, r + dr, 1);
            while on_board(nf, nr) && dist <= reach {
                let t = self.sq[at(nf, nr)];
                if t != EMPTY {
                    if color_of(t) != black { out.push(Move::new(from, at(nf, nr), true)) }
                    break;
                }
                out.push(Move::new(from, at(nf, nr), false));
                nf += df; nr += dr; dist += 1;
            }
        }
    }

    /// Mexico: sliders pass through their own pawns.
    fn slide_through_pawns(&self, out: &mut Vec<Move>, from: usize, black: bool, dirs: &[(i8, i8)]) {
        let (f, r) = (file_of(from), rank_of(from));
        for &(df, dr) in dirs {
            for i in 1..8 {
                let (nf, nr) = (f + df * i, r + dr * i);
                if !on_board(nf, nr) { break }
                let t = self.sq[at(nf, nr)];
                if t != EMPTY {
                    if color_of(t) == black && kind_of(t) == PAWN { continue }
                    if color_of(t) != black { out.push(Move::new(from, at(nf, nr), true)) }
                    break;
                }
                out.push(Move::new(from, at(nf, nr), false));
            }
        }
    }

    fn pawn(&self, out: &mut Vec<Move>, from: usize, black: bool) {
        let (f, r) = (file_of(from), rank_of(from));
        let dir: i8 = if black { -1 } else { 1 };
        let start = if black { 6 } else { 1 };
        let ahead = r + dir;
        if (0..8).contains(&ahead) && self.sq[at(f, ahead)] == EMPTY {
            out.push(Move::new(from, at(f, ahead), false));
            if r == start {
                let double = r + 2 * dir;
                if !(0..8).contains(&double) || self.sq[at(f, double)] == EMPTY {
                    out.push(Move::new(from, at(f, double), false));
                }
            }
        }
        if (0..8).contains(&ahead) {
            for nf in [f - 1, f + 1] {
                if (0..8).contains(&nf) {
                    let t = self.sq[at(nf, ahead)];
                    if t != EMPTY && color_of(t) != black { out.push(Move::new(from, at(nf, ahead), true)) }
                }
            }
        }
        if let Some(ep) = self.ep {
            let (ef, er) = (file_of(ep as usize), rank_of(ep as usize));
            if er == ahead && (ef - f).abs() == 1 {
                out.push(Move { from: from as u8, to: ep, capture: true, ep: true, castle: false });
            }
        }
    }

    /// board._can_attack: standard moves only, a pawn's pushes included.
    fn can_attack(&self, from: usize, target: usize) -> bool {
        let p = self.sq[from];
        let black = color_of(p);
        let (pf, pr) = (file_of(from), rank_of(from));
        let (tf, tr) = (file_of(target), rank_of(target));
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
                    return dr == 2 * dir && pr == start && self.sq[at(pf, pr + dir)] == EMPTY;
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
                    if self.sq[at(f, r)] != EMPTY { return false }
                    f += sf; r += sr;
                }
                true
            }
        }
    }

    fn attackers(&self, target: usize, by_black: bool) -> usize {
        (0..64).filter(|&s| self.sq[s] != EMPTY && color_of(self.sq[s]) == by_black && self.can_attack(s, target)).count()
    }

    fn attacked(&self, target: usize, by_black: bool) -> bool {
        (0..64).any(|s| self.sq[s] != EMPTY && color_of(self.sq[s]) == by_black && self.can_attack(s, target))
    }

    fn castling(&self, out: &mut Vec<Move>, from: usize, black: bool) {
        if self.sq[from] & MOVED != 0 { return }
        let rank = from / 8;
        let sq = |file: usize| self.sq[rank * 8 + file];
        let own_rook = |p: u8| p != EMPTY && kind_of(p) == ROOK && color_of(p) == black && p & MOVED == 0;
        let safe = |files: &[usize]| files.iter().all(|&f| !self.attacked(rank * 8 + f, !black));
        if own_rook(sq(7)) && sq(5) == EMPTY && sq(6) == EMPTY && safe(&[4, 5, 6]) {
            out.push(Move { from: from as u8, to: (rank * 8 + 6) as u8, capture: false, ep: false, castle: true });
        }
        if own_rook(sq(0)) && sq(1) == EMPTY && sq(2) == EMPTY && sq(3) == EMPTY && safe(&[4, 3, 2]) {
            out.push(Move { from: from as u8, to: (rank * 8 + 2) as u8, capture: false, ep: false, castle: true });
        }
    }

    /// Vatican City's pope: one or two squares in any direction, no jumping.
    fn pope(&self, out: &mut Vec<Move>, from: usize, black: bool) {
        let (f, r) = (file_of(from), rank_of(from));
        for df in -1..=1 { for dr in -1..=1 {
            if df == 0 && dr == 0 { continue }
            let (f1, r1) = (f + df, r + dr);
            if !on_board(f1, r1) { continue }
            let t1 = self.sq[at(f1, r1)];
            if t1 != EMPTY {
                if color_of(t1) != black { out.push(Move::new(from, at(f1, r1), true)) }
            } else {
                out.push(Move::new(from, at(f1, r1), false));
                let (f2, r2) = (f + 2 * df, r + 2 * dr);
                if on_board(f2, r2) {
                    let t2 = self.sq[at(f2, r2)];
                    if t2 == EMPTY || color_of(t2) != black { out.push(Move::new(from, at(f2, r2), t2 != EMPTY)) }
                }
            }
        }}
    }

    /// One piece's moves under its country's rules (rules.get_legal_moves).
    fn piece_moves(&self, out: &mut Vec<Move>, s: usize, black: bool) {
        use Country::*;
        let c = self.country(black);
        let (f, r) = (file_of(s), rank_of(s));
        let dir: i8 = if black { -1 } else { 1 };
        match kind_of(self.sq[s]) {
            PAWN => match c {
                Australia => {   // one step backward, captures backward, no double step
                    let back = -dir;
                    if on_board(f, r + back) && self.sq[at(f, r + back)] == EMPTY { out.push(Move::new(s, at(f, r + back), false)) }
                    for df in [-1, 1] {
                        if on_board(f + df, r + back) {
                            let t = self.sq[at(f + df, r + back)];
                            if t != EMPTY && color_of(t) != black { out.push(Move::new(s, at(f + df, r + back), true)) }
                        }
                    }
                }
                Usa => {   // pushes as usual; captures diagonally but stays in place
                    let start = out.len();
                    self.pawn(out, s, black);
                    let mut i = start;
                    while i < out.len() { if out[i].capture { out.remove(i); } else { i += 1 } }
                    for df in [-1, 1] {
                        if on_board(f + df, r + dir) {
                            let t = self.sq[at(f + df, r + dir)];
                            if t != EMPTY && color_of(t) != black { out.push(Move::new(s, at(f + df, r + dir), true)) }
                        }
                    }
                }
                _ => {
                    let start = out.len();
                    self.pawn(out, s, black);
                    match c {
                        Uk => {   // also captures straight ahead
                            if on_board(f, r + dir) {
                                let t = self.sq[at(f, r + dir)];
                                if t != EMPTY && color_of(t) != black { out.push(Move::new(s, at(f, r + dir), true)) }
                            }
                        }
                        France => {   // en passant against any adjacent enemy pawn, at any time
                            for df in [-1, 1] {
                                if !on_board(f + df, r) { continue }
                                let enemy = self.sq[at(f + df, r)];
                                if enemy != EMPTY && kind_of(enemy) == PAWN && color_of(enemy) != black {
                                    if on_board(f + df, r + dir) && self.sq[at(f + df, r + dir)] == EMPTY {
                                        let to = at(f + df, r + dir) as u8;
                                        if !out[start..].iter().any(|m| m.to == to && m.ep) {
                                            out.push(Move { from: s as u8, to, capture: true, ep: true, castle: false });
                                        }
                                    }
                                }
                            }
                        }
                        Russia => {   // retreat any distance down the file, no captures
                            let back = -dir;
                            for dist in 1..8 {
                                let nr = r + back * dist;
                                if !(0..8).contains(&nr) || self.sq[at(f, nr)] != EMPTY { break }
                                out.push(Move::new(s, at(f, nr), false));
                            }
                        }
                        _ => {}
                    }
                }
            },
            KNIGHT => self.step(out, s, black, &KNIGHT_OFF),
            BISHOP => if c == Mexico { self.slide_through_pawns(out, s, black, &DIAGONAL) } else { self.slide(out, s, black, &DIAGONAL, 8) },
            ROOK => match c {
                Usa => self.slide(out, s, black, &STRAIGHT, 5),   // tanks
                Mexico => self.slide_through_pawns(out, s, black, &STRAIGHT),
                _ => self.slide(out, s, black, &STRAIGHT, 8),
            },
            QUEEN => match c {
                Jeff => self.slide(out, s, black, &STRAIGHT, 8),
                Mexico => self.slide_through_pawns(out, s, black, &ALL_DIRS),
                _ => { self.slide(out, s, black, &STRAIGHT, 8); self.slide(out, s, black, &DIAGONAL, 8) }
            },
            KING => match c {
                Uk => { self.slide(out, s, black, &STRAIGHT, 8); self.slide(out, s, black, &DIAGONAL, 8); self.castling(out, s, black) }
                Vatican => self.pope(out, s, black),
                France => { self.step(out, s, black, &KING_OFF); self.castling(out, s, black); self.step(out, s, black, &KNIGHT_OFF) }
                _ => { self.step(out, s, black, &KING_OFF); self.castling(out, s, black) }
            },
            _ => {}
        }
    }

    /// The defending side's vetoes (allows_capture_at, veto_opponent_move).
    fn defender_allows(&self, m: &Move, black: bool) -> bool {
        let defender = self.country(!black);
        let target = self.sq[m.to as usize];
        if target != EMPTY && color_of(target) != black {
            let guarded = match defender {
                Country::Usa => kind_of(target) == ROOK,      // tanks need two attackers
                Country::India => kind_of(target) == KNIGHT,  // so do Indian knights
                _ => false,
            };
            if guarded && self.attackers(m.to as usize, black) < 2 { return false }
        }
        if defender == Country::Mexico {   // the pawn wall on Mexico's fourth rank
            let wall: i8 = if !black { 4 } else { 3 };   // the defender's wall rank
            let (fr, tr) = (rank_of(m.from as usize), rank_of(m.to as usize));
            if fr.min(tr) < wall && wall < fr.max(tr) {
                let (ff, tf) = (file_of(m.from as usize), file_of(m.to as usize));
                for f in ff.min(tf)..=ff.max(tf) {
                    let p = self.sq[at(f, wall)];
                    if p != EMPTY && kind_of(p) == PAWN && color_of(p) == !black { return false }
                }
            }
        }
        true
    }

    /// Every legal move for the side to move (engine.get_effective_legal_moves).
    pub fn moves(&self, out: &mut Vec<Move>) {
        out.clear();
        if self.over.is_some() { return }
        let black = self.black_to_move;
        for s in 0..64 {
            let p = self.sq[s];
            if p == EMPTY || color_of(p) != black { continue }
            let start = out.len();
            self.piece_moves(out, s, black);
            let mut i = start;
            while i < out.len() { if self.defender_allows(&out[i], black) { i += 1 } else { out.remove(i); } }
        }
    }

    // ---- making a move (rules.apply_move, on_opponent_move, _apply_search_move) ----

    fn take(&mut self, s: usize, caps: &mut Captures) {
        if self.sq[s] != EMPTY { caps.push(self.sq[s]); self.sq[s] = EMPTY }
    }

    /// The 3×3 (Germany, Saudi Arabia, Japan) blast: only enemy pieces go.
    fn blast_enemies(&mut self, to: usize, black: bool, caps: &mut Captures) {
        let (tf, tr) = (file_of(to), rank_of(to));
        for df in -1..=1 { for dr in -1..=1 {
            if on_board(tf + df, tr + dr) {
                let s = at(tf + df, tr + dr);
                if self.sq[s] != EMPTY && color_of(self.sq[s]) != black { self.take(s, caps) }
            }
        }}
    }

    fn put(&mut self, s: usize, piece: u8, id: u8) { self.sq[s] = piece; self.id[s] = id }

    /// CountryRules.apply_move; `promote_rank` is where pawns promote (Australia: its own back rank).
    fn apply_base(&mut self, m: Move, caps: &mut Captures, promote_rank: i8) {
        let (from, to) = (m.from as usize, m.to as usize);
        let (piece, id) = (self.sq[from], self.id[from]);
        if piece == EMPTY { return }
        self.sq[from] = EMPTY;
        if m.ep { self.take(at(file_of(to), rank_of(from)), caps) } else { self.take(to, caps) }
        let mut moved = piece | MOVED;
        if kind_of(piece) == PAWN && rank_of(to) == promote_rank { moved = (moved & !KIND) | QUEEN }
        self.put(to, moved, id);
        if m.castle {
            let rank = from / 8;
            let (rf, rt) = if to % 8 > from % 8 { (7, 5) } else { (0, 3) };
            let (rook, rid) = (self.sq[rank * 8 + rf], self.id[rank * 8 + rf]);
            if rook != EMPTY { self.sq[rank * 8 + rf] = EMPTY; self.put(rank * 8 + rt, rook | MOVED, rid) }
        }
    }

    fn apply(&mut self, m: Move, caps: &mut Captures) {
        use Country::*;
        let black = self.black_to_move;
        let side = black as usize;
        let (from, to) = (m.from as usize, m.to as usize);
        let piece = self.sq[from];
        let kind = kind_of(piece);
        let normal_promotion: i8 = if black { 0 } else { 7 };
        match self.country(black) {
            Usa if kind == PAWN && m.capture => self.take(to, caps),   // capture in place
            Germany if kind == KNIGHT && m.capture => { self.sq[from] = EMPTY; self.blast_enemies(to, black, caps) }
            Saudi if kind == BISHOP && m.capture => { self.sq[from] = EMPTY; self.blast_enemies(to, black, caps) }
            Japan if kind == BISHOP && m.capture => { self.sq[from] = EMPTY; self.blast_enemies(to, black, caps) }
            Japan => {
                self.apply_base(m, caps, normal_promotion);
                // Pawns become bishops on the sixth rank (white) / third rank (black).
                let dest = self.sq[to];
                if kind == PAWN && dest != EMPTY && (if black { rank_of(to) <= 1 } else { rank_of(to) >= 6 }) {
                    self.sq[to] = (dest & !KIND) | BISHOP;
                }
            }
            Jeff if kind == QUEEN && m.capture => {   // 5×5 blast takes every piece, Jeff's own too
                self.sq[from] = EMPTY;
                let (tf, tr) = (file_of(to), rank_of(to));
                for df in -2..=2 { for dr in -2..=2 {
                    if on_board(tf + df, tr + dr) { self.take(at(tf + df, tr + dr), caps) }
                }}
            }
            Mexico if kind == PAWN && rank_of(to) == normal_promotion => {   // reaches the end but stays a pawn
                let id = self.id[from];
                self.sq[from] = EMPTY;
                self.take(to, caps);
                self.put(to, piece | MOVED, id);
            }
            Australia => {
                self.apply_base(m, caps, if black { 7 } else { 0 });
                self.state[side].half_move_clock += 1;
                self.process_poison(side);
            }
            France => {
                self.apply_base(m, caps, normal_promotion);
                let st = &mut self.state[side];
                st.move_count += 1;
                if !st.queen_removed && st.move_count >= st.queen_killed_at {
                    for s in 0..64 {
                        let p = self.sq[s];
                        if p != EMPTY && color_of(p) == black && kind_of(p) == QUEEN { self.take(s, caps) }
                    }
                    self.state[side].queen_removed = true;
                }
            }
            Colombia => {
                let st = self.state[side];
                let is_boss = st.boss != 0 && st.boss != GONE && self.id[from] == st.boss && !st.boss_dead;
                let reaching = is_boss && st.target == Some(m.to);
                self.apply_base(m, caps, normal_promotion);
                if reaching {
                    if self.sq[to] != EMPTY { self.sq[to] = (self.sq[to] & !KIND) | QUEEN }
                    self.state[side].boss = 0;
                    self.state[side].target = None;
                }
            }
            _ => self.apply_base(m, caps, normal_promotion),
        }
    }

    fn rebirth_square(&self, black: bool) -> Option<usize> {
        let home_rank: i8 = if black { 7 } else { 0 };
        let home = at(3, home_rank);
        if self.sq[home] == EMPTY { return Some(home) }
        (0..64).filter(|&s| self.sq[s] == EMPTY).min_by_key(|&s| {
            let (f, r) = (file_of(s), rank_of(s));
            ((f - 3).abs().max((r - home_rank).abs()), (r - home_rank).abs(), (f - 3).abs(), f)
        })
    }

    fn spawn_doll(&mut self, side: usize) {
        let st = &mut self.state[side];
        if st.nesting_index as usize >= NESTING_CHAIN.len() { return }
        let kind = NESTING_CHAIN[st.nesting_index as usize];
        st.nesting_index += 1;
        let black = side == 1;
        if let Some(s) = self.rebirth_square(black) {
            let id = self.next_id;
            self.next_id = self.next_id.wrapping_add(1).max(1);
            self.put(s, kind | if black { BLACK } else { 0 } | MOVED | DOLL, id);
        }
    }

    fn process_poison(&mut self, side: usize) {
        let st = self.state[side];
        let mut kept = [Poison::default(); MAX_POISON];
        let mut n = 0;
        for e in &st.poison[..st.poison_len as usize] {
            let mut e = *e;
            let Some(s) = self.square_of(e.id) else { continue };
            if rank_of(s) != e.cure_rank as i8 { e.left_home = true }
            if e.left_home && rank_of(s) == e.cure_rank as i8 { continue }   // cured
            if self.state[side].half_move_clock >= e.expiry { self.sq[s] = EMPTY; continue }   // the poison kills
            kept[n] = e; n += 1;
        }
        self.state[side].poison = kept;
        self.state[side].poison_len = n as u8;
    }

    /// The non-moving side's reaction to a move (on_opponent_move).
    fn react(&mut self, m: Move, caps: &Captures) {
        use Country::*;
        let black = !self.black_to_move;   // the side reacting
        let side = black as usize;
        match self.country(black) {
            Ndongo => {   // with no king left, a lone queen becomes the king
                if !self.has(black, KING) {
                    let queens: Vec<usize> = (0..64).filter(|&s| self.is(s, black, QUEEN)).collect();
                    if queens.len() == 1 { self.sq[queens[0]] = (self.sq[queens[0]] & !KIND) | KING }
                }
            }
            Russia => {
                for &c in &caps.items[..caps.len] {
                    if color_of(c) != black || kind_of(c) == KING { continue }
                    if kind_of(c) == QUEEN && !self.state[side].nesting_started {
                        self.state[side].nesting_started = true;
                        self.spawn_doll(side);
                    } else if c & DOLL != 0 {
                        self.spawn_doll(side);
                    }
                }
            }
            Australia => {
                self.state[side].half_move_clock += 1;
                let count = (0..64).filter(|&s| self.is(s, black, BISHOP)).count() as i32;
                if count < self.state[side].bishop_count {
                    // The captor poisoned: on the target square, or where a USA pawn stood.
                    let mut captor = m.to as usize;
                    if self.sq[captor] == EMPTY { captor = m.from as usize }
                    let p = self.sq[captor];
                    if p != EMPTY && color_of(p) != black {
                        let white_captor = !color_of(p);
                        let cure_rank: u8 = if kind_of(p) == PAWN { if white_captor { 1 } else { 6 } } else if white_captor { 0 } else { 7 };
                        let st = &mut self.state[side];
                        let duration = if st.half_move_clock > 40 { 2 } else { 4 };
                        if (st.poison_len as usize) < MAX_POISON {
                            st.poison[st.poison_len as usize] = Poison { id: self.id[captor], expiry: st.half_move_clock + duration,
                                cure_rank, left_home: rank_of(captor) != cure_rank as i8 };
                            st.poison_len += 1;
                        }
                    }
                }
                self.state[side].bishop_count = count;
                self.process_poison(side);
            }
            Colombia => {
                let boss = self.state[side].boss;
                if boss != 0 && self.square_of(boss).is_none() {
                    self.state[side].boss_dead = true;
                    self.state[side].boss = 0;
                }
            }
            _ => {}
        }
    }

    #[inline] fn is(&self, s: usize, black: bool, kind: u8) -> bool {
        let p = self.sq[s];
        p != EMPTY && color_of(p) == black && kind_of(p) == kind
    }
    fn has(&self, black: bool, kind: u8) -> bool { (0..64).any(|s| self.is(s, black, kind)) }

    /// find_royal_piece: the king, or for Ndongo any queen while it has no king.
    fn has_royal(&self, black: bool) -> bool {
        self.has(black, KING) || (self.country(black) == Country::Ndongo && self.has(black, QUEEN))
    }

    pub fn make(&mut self, m: Move) {
        let black = self.black_to_move;
        let mut caps = Captures::new();
        self.apply(m, &mut caps);
        self.ep = None;
        let (from, to) = (m.from as usize, m.to as usize);
        let landed = self.sq[to];
        if landed != EMPTY && kind_of(landed) == PAWN && (rank_of(to) - rank_of(from)).abs() == 2 {
            self.ep = Some(at(file_of(to), (rank_of(to) + rank_of(from)) / 2) as u8);
        }
        self.react(m, &caps);
        if !self.has_royal(!black) { self.over = Some(Some(black)) }
        else if !self.has_royal(black) { self.over = Some(Some(!black)) }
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

// ---- search (a simple stand-in until the Python search is ported) --------------------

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

impl Default for Searcher { fn default() -> Self { Self::new() } }

impl Searcher {
    pub fn new() -> Searcher { Searcher { tt: vec![Entry::default(); 1 << 20], nodes: 0 } }

    fn order(p: &Position, moves: &mut [Move], best: u16) {
        moves.sort_by_key(|m| {
            if ((m.from as u16) << 8 | m.to as u16) == best { return -1_000_000 }
            if m.capture { -(10 * VALUE[kind_of(p.sq[m.to as usize]) as usize] - VALUE[kind_of(p.sq[m.from as usize]) as usize]) - 1000 } else { 0 }
        });
    }

    fn terminal(p: &Position, ply: i32) -> i32 {
        // After a winning move the side to move is not switched, so the winner is the mover.
        match p.over { Some(Some(b)) if b == p.black_to_move => MATE - ply, Some(Some(_)) => -(MATE - ply), _ => 0 }
    }

    fn quiesce(&mut self, p: &Position, mut alpha: i32, beta: i32, ply: i32) -> i32 {
        self.nodes += 1;
        if p.over.is_some() { return Self::terminal(p, ply) }
        let stand = evaluate(p);
        if stand >= beta { return stand }
        if stand > alpha { alpha = stand }
        let mut moves = Vec::with_capacity(48);
        p.moves(&mut moves);
        moves.retain(|m| m.capture);
        Self::order(p, &mut moves, 0);
        for m in moves {
            let mut n = *p; n.make(m);
            let s = if n.over.is_some() { Self::terminal(&n, ply + 1) } else { -self.quiesce(&n, -beta, -alpha, ply + 1) };
            if s >= beta { return s }
            if s > alpha { alpha = s }
        }
        alpha
    }

    fn search(&mut self, p: &Position, depth: i32, mut alpha: i32, beta: i32, ply: i32) -> i32 {
        if depth <= 0 { return self.quiesce(p, alpha, beta, ply) }
        self.nodes += 1;
        let key = p.hash();
        let slot = (key as usize) & (self.tt.len() - 1);
        let e = self.tt[slot];
        let mut best_move = 0u16;
        if e.key == key {
            best_move = e.best;
            if e.depth as i32 >= depth && (e.flag == 0 || (e.flag == 1 && e.score >= beta) || (e.flag == 2 && e.score <= alpha)) {
                return e.score;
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
            let s = if n.over.is_some() { Self::terminal(&n, ply + 1) } else { -self.search(&n, depth - 1, -beta, -alpha, ply + 1) };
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
                let s = if n.over.is_some() { Self::terminal(&n, 1) } else { -self.search(&n, d - 1, -beta, -alpha, 1) };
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
