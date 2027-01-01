"""Opening positions and games from text, and writing them out: the reader's public interface.

python-chess is the oracle here (tests only): it writes PGNs with comments, variations and annotations for the reader to
open, and reads our PGN back. Run:  python test_loader.py
"""
from __future__ import annotations

import glob
import io
import random
import sys
import unittest
from pathlib import Path

import chess
import chess.pgn

import loader

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "board"))
import tboard as tb  # noqa: E402

GAMES = r"C:\data\tacktixs\data\games\gap300-all\band=1500\split=test\*.parquet"


def play(root: str, moves) -> str:
    board = tb.Board(root)
    for uci in moves:
        board.push(tb.Move.from_uci(uci))
    return board.fen()


class FenTests(unittest.TestCase):
    def test_a_fen_opens_as_a_position_with_no_moves(self) -> None:
        loaded = loader.read_text("  rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1  \n")
        self.assertEqual(loaded.moves, ())
        self.assertEqual(loaded.root, "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1")

    def test_a_fen_without_move_counters_opens(self) -> None:
        self.assertEqual(loader.read_text("4k3/8/8/8/8/8/8/4K3 w - -").root, "4k3/8/8/8/8/8/8/4K3 w - - 0 1")

    def test_an_impossible_fen_says_why(self) -> None:
        with self.assertRaisesRegex(loader.LoadError, "White has no king"):
            loader.read_text("8/8/8/8/8/8/8/4k3 w - - 0 1")

    def test_empty_and_unreadable_text_is_refused_with_a_reason(self) -> None:
        for text in ("", "   \n ", "hello there", "e4 is a good move", "1. Zz9"):
            with self.assertRaises(loader.LoadError, msg=text):
                loader.read_text(text)


class PgnTests(unittest.TestCase):
    def test_a_plain_game_gives_its_moves(self) -> None:
        loaded = loader.read_text("1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0")
        self.assertEqual(loaded.moves, ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6"))
        self.assertEqual(loaded.root, tb.STARTING_FEN)

    def test_tags_comments_variations_nags_and_marks_are_skipped(self) -> None:
        text = '''[Event "Test"]
[White "A"]
[Black "B"]
[Result "1-0"]

1. e4 {the king's pawn; "best by test"} e5 (1... c5 2. Nf3 (2. c3 d5) 2... d6) 2. Nf3! $1 Nc6?! ; a line comment
3. Bb5 a6 {more} 4. Ba4 1-0
'''
        loaded = loader.read_text(text)
        self.assertEqual(loaded.moves, ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5a4"))
        self.assertTrue(any("Variations were skipped" in n for n in loaded.notes))

    def test_whichever_comment_starts_first_wins(self) -> None:
        self.assertEqual(loader.read_text("1. e4 ; a line comment with { an open brace\n e5 2. Nf3").moves,
                         ("e2e4", "e7e5", "g1f3"))
        self.assertEqual(loader.read_text("1. e4 { a brace comment with ; a semicolon } e5 2. Nf3").moves,
                         ("e2e4", "e7e5", "g1f3"))
        self.assertEqual(loader.read_text("1. e4 e5 ( 1... c5 { ) } 2. Nf3 ) 2. Nf3").moves, ("e2e4", "e7e5", "g1f3"))

    def test_move_numbers_for_black_and_glued_numbers_are_read(self) -> None:
        self.assertEqual(loader.read_text("1.e4 e5 2.Nf3").moves, ("e2e4", "e7e5", "g1f3"))

    def test_castling_promotion_and_en_passant_in_text(self) -> None:
        loaded = loader.read_text("1. e4 a6 2. e5 d5 3. exd6 Nf6 4. Nf3 e6 5. Be2 Be7 6. O-O O-O 7. d7 Qxd7 *")
        self.assertEqual(loaded.moves[4], "e5d6")
        self.assertIn("e1g1", loaded.moves)
        self.assertEqual(loader.read_text('[SetUp "1"]\n[FEN "8/P6k/8/8/8/8/8/K7 w - - 0 1"]\n\n1. a8=N+ Kg6').moves,
                         ("a7a8n", "h7g6"))

    def test_a_game_from_a_set_up_position_starts_there_even_with_black_to_move(self) -> None:
        text = '[SetUp "1"]\n[FEN "4k3/8/8/8/8/8/4P3/4K3 b - - 0 1"]\n\n1... Kd7 2. e4'
        loaded = loader.read_text(text)
        self.assertEqual(loaded.root, "4k3/8/8/8/8/8/4P3/4K3 b - - 0 1")
        self.assertEqual(loaded.moves, ("e8d7", "e2e4"))

    def test_only_the_first_game_is_opened_and_the_person_is_told(self) -> None:
        text = '[Event "1"]\n\n1. e4 e5 1-0\n\n[Event "2"]\n\n1. d4 d5 0-1\n'
        loaded = loader.read_text(text)
        self.assertEqual(loaded.moves, ("e2e4", "e7e5"))
        self.assertTrue(any("first" in n for n in loaded.notes))

    def test_an_illegal_move_names_the_move_and_its_number(self) -> None:
        with self.assertRaisesRegex(loader.LoadError, r"Move 3 \(e5\) is not legal"):
            loader.read_text("1. e4 e5 2. e5")
        with self.assertRaisesRegex(loader.LoadError, r"Move 5 \(Nf6\) is not legal"):
            loader.read_text("1. e4 e5 2. Nf3 Nf6 3. Nf6")

    def test_variants_are_refused(self) -> None:
        with self.assertRaisesRegex(loader.LoadError, "standard chess"):
            loader.read_text('[Variant "Chess960"]\n\n1. e4 e5')

    def test_a_byte_order_mark_and_windows_line_endings_are_fine(self) -> None:
        loaded = loader.read_text('\ufeff[Event "x"]\r\n\r\n1. e4 e5\r\n2. Nf3 *\r\n')
        self.assertEqual(loaded.moves, ("e2e4", "e7e5", "g1f3"))

    def test_a_pgn_with_no_moves_opens_its_starting_position(self) -> None:
        self.assertEqual(loader.read_text('[Event "x"]\n[Result "*"]\n\n*\n').moves, ())


class NoSiteLinksTests(unittest.TestCase):
    def test_links_to_game_sites_are_refused_not_followed(self) -> None:
        for text in ("https://lichess.org/abcd1234", "lichess.org/abcd1234", "see https://www.chess.com/game/live/123",
                     "http://example.com/game.pgn", "1. e4 e5 {from https://lichess.org/x} 2. Nf3"):
            with self.assertRaisesRegex(loader.LoadError, "Links to game sites are not opened", msg=text):
                loader.read_text(text)

    def test_a_pgn_export_from_a_game_site_opens_though_its_tags_name_the_site(self) -> None:
        # Lichess and Chess.com exports carry the game's own address in [Site]/[Link]; that is a label, not a link to open.
        for tags in ('[Site "https://lichess.org/abcd1234"]', '[Site "Chess.com"]\n[Link "https://www.chess.com/game/live/123"]'):
            loaded = loader.read_text(f'[Event "Rated Blitz game"]\n{tags}\n[Result "*"]\n\n1. e4 e5 2. Nf3 Nc6 *\n')
            self.assertEqual(loaded.moves, ("e2e4", "e7e5", "g1f3", "b8c6"), tags)

    def test_a_link_hidden_among_the_tags_of_a_position_only_text_is_still_refused(self) -> None:
        with self.assertRaisesRegex(loader.LoadError, "Links to game sites are not opened"):
            loader.read_text("[Site \"x\"]\nhttps://lichess.org/abcd1234\n")

    def test_the_reader_makes_no_network_calls(self) -> None:
        source = (HERE / "loader.py").read_text(encoding="utf-8")
        for word in ("urllib", "requests", "socket", "http.client", "urlopen"):
            self.assertNotIn(word, source.replace('"https?://', ""), word)


class WriteAndReadBackTests(unittest.TestCase):
    def test_the_pgn_of_a_short_game_reads_back_to_the_same_position(self) -> None:
        moves = ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5"]
        text = loader.to_pgn(tb.STARTING_FEN, moves)
        self.assertIn('[Result "*"]', text)
        self.assertIn("1. e4 e5 2. Nf3 Nc6 3. Bb5 *", text)
        back = loader.read_text(text)
        self.assertEqual((back.root, back.moves), (tb.STARTING_FEN, tuple(moves)))

    def test_a_game_from_a_set_up_position_and_a_finished_game_round_trip(self) -> None:
        root = "4k3/8/8/8/8/8/4P3/4K3 b - - 0 1"
        text = loader.to_pgn(root, ["e8d7", "e2e4"])
        self.assertIn('[FEN "' + root + '"]', text)
        self.assertIn("1... Kd7 2. e4", text)
        back = loader.read_text(text)
        self.assertEqual((back.root, back.moves), (root, ("e8d7", "e2e4")))
        mate = loader.to_pgn(tb.STARTING_FEN, ["f2f3", "e7e5", "g2g4", "d8h4"])
        self.assertTrue(mate.rstrip().endswith("Qh4# 0-1"))
        self.assertEqual(loader.read_text(mate).moves[-1], "d8h4")

    def test_a_position_alone_is_a_pgn_with_no_moves_that_reads_back(self) -> None:
        root = "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"
        back = loader.read_text(loader.to_pgn(root, []))
        self.assertEqual((back.root, back.moves), (root, ()))

    def test_our_pgn_is_a_valid_pgn_to_python_chess(self) -> None:
        moves = ["e2e4", "c7c5", "g1f3", "d7d6", "d2d4", "c5d4", "f3d4", "g8f6", "b1c3", "a7a6"]
        game = chess.pgn.read_game(io.StringIO(loader.to_pgn(tb.STARTING_FEN, moves)))
        self.assertEqual([m.uci() for m in game.mainline_moves()], moves)

    def test_long_lines_are_wrapped(self) -> None:
        moves = ["g1f3", "g8f6", "f3g1", "f6g8"] * 12
        text = loader.to_pgn(tb.STARTING_FEN, moves)
        self.assertTrue(all(len(line) <= 80 for line in text.splitlines()))
        self.assertEqual(loader.read_text(text).moves, tuple(moves))


class AgainstPythonChessTests(unittest.TestCase):
    """python-chess writes the PGN, with every decoration it can; the reader must find the same main line."""

    def decorated_pgn(self, seed: int) -> tuple[str, list[str]]:
        rng = random.Random(seed)
        game = chess.pgn.Game()
        game.headers["Event"] = 'A "quoted" event; with [brackets]'
        node, board, main = game, chess.Board(), []
        for _ in range(rng.randint(10, 60)):
            legal = list(board.legal_moves)
            if not legal:
                break
            move = rng.choice(legal)
            if rng.random() < 0.3 and len(legal) > 1:  # a side line the reader must skip
                other = rng.choice([m for m in legal if m != move])
                node.add_variation(other, comment="side { not } line")
            node = node.add_main_variation(move, comment=rng.choice(["", "a comment", "eval; {?}", "see (1.e4)"]))
            node.nags.add(rng.choice([chess.pgn.NAG_GOOD_MOVE, chess.pgn.NAG_MISTAKE, chess.pgn.NAG_BLUNDER]))
            board.push(move)
            main.append(move.uci())
        text = str(game)
        return text, main

    def test_main_lines_with_comments_variations_and_nags_are_read_exactly(self) -> None:
        for seed in range(150):
            text, main = self.decorated_pgn(seed)
            loaded = loader.read_text(text)
            self.assertEqual(list(loaded.moves), main, f"seed {seed}\n{text}")

    @unittest.skipUnless(glob.glob(GAMES), "needs the Lichess game files")
    def test_real_games_round_trip_through_our_writer_and_reader(self) -> None:
        import pyarrow.parquet as pq
        games = pq.read_table(sorted(glob.glob(GAMES))[0], columns=["moves"]).slice(0, 150).column("moves").to_pylist()
        plies = 0
        for text in games:
            board, moves = tb.Board(), []
            for san in text.split():
                move = board.parse_san(san)
                board.push(move)
                moves.append(move.uci())
            written = loader.to_pgn(tb.STARTING_FEN, moves)
            back = loader.read_text(written)
            self.assertEqual(list(back.moves), moves)
            self.assertEqual(play(back.root, back.moves), board.fen())
            theirs = chess.pgn.read_game(io.StringIO(written))
            self.assertEqual([m.uci() for m in theirs.mainline_moves()], moves)
            plies += len(moves)
        self.assertGreater(plies, 5000)


if __name__ == "__main__":
    unittest.main()
