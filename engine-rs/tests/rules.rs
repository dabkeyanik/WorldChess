//! Fixed checks of the Rust core. The full comparison with the Python engine is
//! tools/compare.py; these pin a few numbers it agreed on, so `cargo test` alone
//! catches a broken build of the rules.
use worldchess_core::Position;

const STATE: &str = "0,15,0,0,0,2,0,-,0,0,-,-";
const NONE: &str = "0000000000000000000000000000000000000000000000000000000000000000";

fn start(board: &str, white: &str, black: &str) -> Position {
    Position::parse(&format!("{board}|{NONE}|{NONE}|w|-|{white}|{black}|{STATE}|{STATE}")).expect("position")
}

const STANDARD: &str = "RNBQKBNRPPPPPPPP................................pppppppprnbqkbnr";

/// Perft counts from the starting position, computed by the Python engine.
#[test]
fn perft_matches_python() {
    let cases = [
        ("RNBQKBNRPPPPPPPP................................pppppppprnb.kbnr", "NORMAL", "UK", 3, 9_347),
        ("RNB.KBNRPPPPPPPP................................pppppppprnbqk.nr", "UK", "GERMANY", 3, 10_111),
        ("RNBQK.NRPPPPPPPP................................pppppppprnbqkbnr", "GERMANY", "NORMAL", 3, 9_544),
        (STANDARD, "RUSSIA", "JEFF", 3, 9_462),
        ("RNBQKBNR........................PPPPPPPP........pppppppprnbqkbnr", "AUSTRALIA", "MEXICO", 3, 51_162),
        ("RNBQKBNRPPPPPPPP................................pppppppprnbqqbnr", "FRANCE", "NDONGO", 3, 10_862),
        ("RNBQKBNRPPPPPPPP................................pppppppprnb.kbnr", "NORMAL", "UK", 4, 214_167),
        ("RNB.KBNRPPPPPPPP................................pppppppprnbqk.nr", "UK", "GERMANY", 4, 229_400),
        ("RNBQK.NRPPPPPPPP................................pppppppprnbqkbnr", "GERMANY", "NORMAL", 4, 212_094),
    ];
    for (board, white, black, depth, expected) in cases {
        assert_eq!(start(board, white, black).perft(depth), expected, "{white}-{black} depth {depth}");
    }
}

#[test]
fn uk_king_cannot_castle() {
    // e1 king and h1 rook unmoved, f1 and g1 empty: g1 is only a slide.
    let p = start("RNB.K..RPPPPPPPP................................pppppppprnbqkbnr", "UK", "NORMAL");
    let mut moves = Vec::new();
    p.moves(&mut moves);
    assert!(moves.iter().any(|m| m.uci() == "e1g1" && !m.castle));
    assert!(!moves.iter().any(|m| m.castle));
}

#[test]
fn text_form_round_trips() {
    let text = format!("{STANDARD}|{NONE}|{NONE}|w|-|RUSSIA|JEFF|{STATE}|{STATE}");
    assert_eq!(Position::parse(&text).unwrap().encode(), text);
}

#[test]
fn russian_queen_is_reborn_on_d1_as_a_rook() {
    // White Russia's queen on d4, a black knight takes it; d1 is empty.
    let mut board: Vec<u8> = ".......K".bytes().chain(std::iter::repeat(b'.').take(56)).collect();
    board[3 * 8 + 3] = b'Q'; board[5 * 8 + 4] = b'n'; board[63] = b'k';
    let mut p = Position::parse(&format!("{}|{NONE}|{NONE}|b|-|RUSSIA|NORMAL|{STATE}|{STATE}",
        String::from_utf8(board).unwrap())).unwrap();
    let mut moves = Vec::new();
    p.moves(&mut moves);
    let take = *moves.iter().find(|m| m.uci() == "e6d4").unwrap();
    p.make(take);
    let text = p.encode();
    assert_eq!(&text[3..4], "R", "a rook is reborn on d1: {text}");
    assert_eq!(text.as_bytes()[2 * 65 + 3], b'1', "and marked as a nesting doll");
}

#[test]
fn search_takes_the_king() {
    // White to move can capture the black king with the rook on e1: the search must find it
    // and score it as a win.
    use std::collections::HashSet;
    use worldchess_core::search::{analyze, Limits, Profile, Table, MATE_BOUND};
    let mut board = vec![b'.'; 64];
    board[0] = b'K'; board[4] = b'R'; board[60] = b'k'; board[48] = b'p';
    let p = Position::parse(&format!("{}|{NONE}|{NONE}|w|-|NORMAL|UK|{STATE}|{STATE}",
        String::from_utf8(board).unwrap())).unwrap();
    let a = analyze(&p, &Profile::standard(), &mut Table::exact(), &HashSet::new(), 3, 2, false, Limits::default());
    assert_eq!(a.lines[0].1[0].uci(), "e1e8");
    assert!(a.score >= MATE_BOUND, "score {}", a.score);
}
