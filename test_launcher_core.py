"""test_launcher_core.py — unit tests for launcher_core.

Run:  python -m unittest test_launcher_core -v   (or: python test_launcher_core.py)
Fixtures are real folder trees in a temp dir; PE files are minimal
hand-built headers, enough for pe_machine's MZ/PE/machine reads.
"""
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import launcher_core as core


def write(path, data=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def json_bytes(obj):
    import json
    return json.dumps(obj).encode("utf-8")


def fake_pe(machine):
    """Minimal PE: MZ header, e_lfanew=0x40, PE signature + machine."""
    buf = bytearray(0x48)
    buf[0:2] = b"MZ"
    struct.pack_into("<I", buf, 0x3C, 0x40)
    buf[0x40:0x44] = b"PE\0\0"
    struct.pack_into("<H", buf, 0x44, machine)
    return bytes(buf)


class TestIds(unittest.TestCase):
    def test_extract(self):
        self.assertEqual(core.extract_work_id("RJ123456"), "RJ123456")
        self.assertEqual(core.extract_work_id("[RJ01058687] タイトル"), "RJ01058687")
        self.assertEqual(core.extract_work_id("game_vj1234567_x"), "VJ1234567")
        self.assertEqual(core.extract_work_id("BJ987654"), "BJ987654")
        self.assertEqual(core.extract_work_id("RJ12345"), None)  # 5 digits: too short
        self.assertEqual(core.extract_work_id("ただのフォルダ名"), None)
        self.assertEqual(core.extract_work_id(""), None)
        self.assertEqual(core.extract_work_id("RJ111111_RJ222222"), "RJ111111")

    def test_extract_word_boundary(self):
        # An ASCII letter directly before the prefix makes the
        # "number" part of a longer word, not a work number:
        # without the boundary these yield phantom numbers and
        # could link the wrong game.
        self.assertEqual(core.extract_work_id("OBJ123456"), None)
        self.assertEqual(core.extract_work_id("XRJ123456"), None)
        self.assertEqual(core.extract_work_id("xBJ123456"), None)
        self.assertEqual(core.extract_work_id("ABVJ123456"), None)
        # A digit, a symbol or a Japanese character before the
        # prefix keeps the number valid, as before.
        self.assertEqual(core.extract_work_id("9RJ123456"), "RJ123456")
        self.assertEqual(core.extract_work_id("のRJ123456"), "RJ123456")
        self.assertEqual(core.extract_work_id("(VJ123456)"), "VJ123456")
        # A blocked phantom does not hide a real number later in
        # the same name.
        self.assertEqual(core.extract_work_id("XRJ999999 RJ123456"), "RJ123456")

    def test_protocol(self):
        self.assertEqual(core.parse_protocol_url("nukiroku://launch/RJ123456"), "RJ123456")
        self.assertEqual(core.parse_protocol_url("nukiroku://launch/RJ01058687/"), "RJ01058687")
        self.assertEqual(core.parse_protocol_url("nukiroku:RJ405582"), "RJ405582")
        self.assertEqual(core.parse_protocol_url("nukiroku://launch/"), None)
        self.assertEqual(core.parse_protocol_url("https://example.com/RJ123456"), None)
        self.assertEqual(core.protocol_url("RJ123456"), "nukiroku://launch/RJ123456")

    def test_protocol_image(self):
        img = "https://img.example.jp/modpub/images2/work/RJ123456_img_main.jpg"
        from urllib.parse import quote
        url = "nukiroku://launch/RJ123456?img=" + quote(img, safe="")
        # The id still parses exactly as before with ?img= riding.
        self.assertEqual(core.parse_protocol_url(url), "RJ123456")
        self.assertEqual(core.parse_protocol_image(url), img)
        # No parameter (older pages, hand-typed URLs): None, and
        # the id parse is untouched.
        plain = "nukiroku://launch/RJ123456"
        self.assertEqual(core.parse_protocol_image(plain), None)
        self.assertEqual(core.parse_protocol_url(plain), "RJ123456")
        # Another scheme is never honoured, empty img is no img.
        self.assertEqual(
            core.parse_protocol_image("https://example.com/?img=x"), None)
        self.assertEqual(
            core.parse_protocol_image("nukiroku://launch/RJ123456?img="), None)
        self.assertEqual(core.parse_protocol_image(""), None)
        self.assertEqual(core.parse_protocol_image(None), None)

    def test_protocol_title(self):
        from urllib.parse import quote
        title = "魔法少女☆クエスト 完全版"
        img = "https://img.example.jp/modpub/images2/work/RJ123456_img_main.jpg"
        url = "nukiroku://launch/RJ123456?title=" + quote(title, safe="")
        self.assertEqual(core.parse_protocol_title(url), title)
        # The id parse is untouched by the extra parameter, and
        # title and img can ride on the same URL.
        self.assertEqual(core.parse_protocol_url(url), "RJ123456")
        both = url + "&img=" + quote(img, safe="")
        self.assertEqual(core.parse_protocol_title(both), title)
        self.assertEqual(core.parse_protocol_image(both), img)
        # No parameter / empty / another scheme: None.
        self.assertEqual(core.parse_protocol_title("nukiroku://launch/RJ123456"), None)
        self.assertEqual(core.parse_protocol_title("nukiroku://launch/RJ123456?title="), None)
        self.assertEqual(core.parse_protocol_title("https://example.com/?title=x"), None)
        self.assertEqual(core.parse_protocol_title(""), None)
        self.assertEqual(core.parse_protocol_title(None), None)


class FixtureBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="launcher-test-")
        self.addCleanup(self._clean)

    def _clean(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def p(self, *parts):
        return os.path.join(self.tmp, *parts)


class TestScan(FixtureBase):
    def build_tree(self):
        r1 = self.p("root1")
        write(self.p("root1", "RJ111111 GameA", "GameA.exe"), fake_pe(0x8664))
        write(self.p("root1", "[RJ222222] GameB", "game.exe"), fake_pe(0x14C))
        write(self.p("root1", "Some Game NoID", "play.exe"), fake_pe(0x8664))
        write(self.p("root1", "RJ333333_pack.zip"), b"PK\x03\x04")
        write(self.p("root1", "category", "RJ444444 GameD", "game.exe"), fake_pe(0x8664))
        write(self.p("root1", "readme.txt"), b"hi")
        r2 = self.p("root2")
        write(self.p("root2", "RJ111111 duplicate", "game.exe"), fake_pe(0x8664))
        return r1, r2

    def test_scan(self):
        r1, r2 = self.build_tree()
        links, stats = core.scan_roots([r1, r2])
        # RJ111111 is claimed by folders in BOTH roots: the scan
        # must not guess — it stays unlinked and is reported as
        # a duplicate instead (hardening, 2026-12-10).
        self.assertNotIn("RJ111111", links)
        self.assertEqual(links["RJ222222"], self.p("root1", "[RJ222222] GameB"))
        self.assertEqual(links["RJ444444"], self.p("root1", "category", "RJ444444 GameD"))
        self.assertNotIn("RJ333333", links)          # archive only: not linked
        self.assertEqual(stats["matched"], 2)
        self.assertEqual(stats["archives"], 1)
        self.assertEqual(stats["unmatched"], 1)      # "Some Game NoID"
        self.assertEqual(len(stats["duplicates"]), 1)
        dup = stats["duplicates"][0]
        self.assertEqual(dup[0], "RJ111111")
        self.assertEqual(dup[1], self.p("root1", "RJ111111 GameA"))  # first claimant
        self.assertEqual(dup[2], self.p("root2", "RJ111111 duplicate"))

    def test_scan_missing_root_is_skipped(self):
        links, stats = core.scan_roots([self.p("does-not-exist")])
        self.assertEqual(links, {})
        self.assertEqual(stats["matched"], 0)


class TestScanDuplicates(FixtureBase):
    """A work number claimed by several folders is never
    auto-linked, however many claimants there are: a silent
    guess could start the wrong game."""

    def test_triple_claim_stays_unlinked(self):
        r = self.p("root")
        write(self.p("root", "RJ111111 A", "game.exe"), fake_pe(0x8664))
        write(self.p("root", "RJ111111 B", "game.exe"), fake_pe(0x8664))
        write(self.p("root", "sub", "RJ111111 C", "game.exe"), fake_pe(0x8664))
        write(self.p("root", "RJ222222 fine", "game.exe"), fake_pe(0x8664))
        links, stats = core.scan_roots([r])
        self.assertNotIn("RJ111111", links)
        self.assertEqual(links["RJ222222"], self.p("root", "RJ222222 fine"))
        self.assertEqual(stats["matched"], 1)
        # Both extra claimants are reported against the first.
        self.assertEqual(len(stats["duplicates"]), 2)
        self.assertTrue(all(d[0] == "RJ111111" for d in stats["duplicates"]))
        self.assertEqual(stats["duplicates"][0][1], self.p("root", "RJ111111 A"))


class TestScanDepthAndCap(FixtureBase):
    """The scan reaches MAX_SCAN_DEPTH (8) levels below a root,
    and stops — loudly, via stats["truncated"] — once the total
    number of visited folders hits the cap."""

    def build_chain(self, root_name, intermediates, work_name):
        """root/<intermediates...>/<work folder>/game.exe; returns
        (root, work folder). The work folder's depth below the
        root is len(intermediates) + 1."""
        root = self.p(root_name)
        work = os.path.join(root, *intermediates, work_name)
        write(os.path.join(work, "game.exe"), fake_pe(0x8664))
        return root, work

    def test_work_folders_at_depth_5_to_8_are_found(self):
        for depth in (5, 6, 7, 8):
            mids = ["lv%d" % i for i in range(1, depth)]  # depth-1 folders
            root, work = self.build_chain(
                "deep%d" % depth, mids, "RJ555555 Game")
            links, stats = core.scan_roots([root])
            self.assertEqual(links.get("RJ555555"), work, "depth %d" % depth)
            self.assertFalse(stats["truncated"])

    def test_depth_9_is_beyond_the_scan(self):
        mids = ["lv%d" % i for i in range(1, 9)]  # work folder at depth 9
        root, work = self.build_chain("deep9", mids, "RJ666666 Game")
        links, stats = core.scan_roots([root])
        self.assertNotIn("RJ666666", links)

    def test_dir_cap_truncates_and_says_so(self):
        mids = ["lv%d" % i for i in range(1, 7)]  # work folder at depth 7
        root, work = self.build_chain("capped", mids, "RJ777777 Game")
        links, stats = core.scan_roots([root], max_dirs=3)
        self.assertTrue(stats["truncated"])
        self.assertEqual(stats["dirs_seen"], 3)
        self.assertNotIn("RJ777777", links)
        # the same tree under the default cap scans fully
        links, stats = core.scan_roots([root])
        self.assertFalse(stats["truncated"])
        self.assertEqual(links.get("RJ777777"), work)


class TestTitleCandidates(FixtureBase):
    """title_candidates suggests folders whose NAME matches a
    work's title, for works the number scan cannot link. It
    never links anything itself — the user picks in the
    dialog — so a miss costs nothing and a wrong guess is
    never applied."""

    def test_full_title_in_folder_name(self):
        root = self.p("root")
        target = self.p("root", "【特典付き】魔法少女クエスト 完全版")
        write(os.path.join(target, "game.exe"), fake_pe(0x8664))
        write(self.p("root", "関係ないフォルダ", "game.exe"), fake_pe(0x8664))
        cands = core.title_candidates([root], "魔法少女クエスト", {})
        self.assertEqual(cands, [target])

    def test_normalization_washes_decoration(self):
        root = self.p("root")
        target = self.p("root", "[MAGICAL GIRL QUEST]")
        write(os.path.join(target, "game.exe"), fake_pe(0x8664))
        # Full-width letters, case, the ☆ and the spaces all
        # wash out in normalization, on both sides.
        cands = core.title_candidates([root], "Ｍagical☆Girl Quest", {})
        self.assertEqual(cands, [target])

    def test_leading_part_match(self):
        root = self.p("root")
        # The folder carries the title's head but not its tail.
        target = self.p("root", "あいうえおかきくけこ 別作品")
        write(os.path.join(target, "game.exe"), fake_pe(0x8664))
        cands = core.title_candidates(
            [root], "あいうえおかきくけこさしすせそ", {})
        self.assertEqual(cands, [target])

    def test_shared_run_match(self):
        root = self.p("root")
        # No shared prefix, but a 7-char run from the title's
        # middle — at least 6 chars and at least half of the
        # 12-char title.
        target = self.p("root", "ZZかきくけこさしZZ")
        write(os.path.join(target, "game.exe"), fake_pe(0x8664))
        cands = core.title_candidates(
            [root], "あいうえおかきくけこさし", {})
        self.assertEqual(cands, [target])

    def test_weak_match_is_no_candidate(self):
        root = self.p("root")
        write(self.p("root", "かきく", "game.exe"), fake_pe(0x8664))
        # Only a 3-char run in common: below every threshold.
        self.assertEqual(
            core.title_candidates([root], "あいうえおかきくけこ", {}), [])

    def test_short_title_yields_nothing(self):
        root = self.p("root")
        write(self.p("root", "あい", "game.exe"), fake_pe(0x8664))
        # A normalised title under 4 chars is too little to go
        # on — even a folder named exactly that is not offered.
        self.assertEqual(core.title_candidates([root], "あい", {}), [])
        self.assertEqual(core.title_candidates([root], "", {}), [])
        self.assertEqual(core.title_candidates([root], None, {}), [])
        self.assertEqual(
            core.title_candidates([self.p("missing")], "魔法少女クエスト", {}), [])

    def test_linked_folder_is_excluded(self):
        root = self.p("root")
        target = self.p("root", "魔法少女クエスト")
        write(os.path.join(target, "game.exe"), fake_pe(0x8664))
        # The folder already belongs to another work: hands off.
        links = {"RJ999999": {"path": target}}
        self.assertEqual(
            core.title_candidates([root], "魔法少女クエスト", links), [])
        # The same folder is offered when it is not linked.
        self.assertEqual(
            core.title_candidates([root], "魔法少女クエスト", {}), [target])
        # links defaults to None: same as an empty table.
        self.assertEqual(
            core.title_candidates([root], "魔法少女クエスト"), [target])

    def test_numbered_folder_is_excluded(self):
        root = self.p("root")
        write(self.p("root", "RJ123456 魔法少女クエスト", "game.exe"),
              fake_pe(0x8664))
        # A folder whose name carries a work number is the
        # number scan's territory, however well the rest of
        # the name matches the title.
        self.assertEqual(
            core.title_candidates([root], "魔法少女クエスト", {}), [])

    def test_candidate_in_a_subfolder(self):
        root = self.p("root")
        target = self.p("root", "カテゴリ", "魔法少女クエスト")
        write(os.path.join(target, "game.exe"), fake_pe(0x8664))
        self.assertEqual(
            core.title_candidates([root], "魔法少女クエスト", {}), [target])

    def test_strength_order(self):
        root = self.p("root")
        title = "あいうえおかきくけこさし"
        # Scanned first (name order) but only a shared-run match.
        weak = self.p("root", "AAA かきくけこさし")
        write(os.path.join(weak, "game.exe"), fake_pe(0x8664))
        # The whole title in the name beats it despite the
        # later scan position.
        strong = self.p("root", "ZZZ あいうえおかきくけこさし完全版")
        write(os.path.join(strong, "game.exe"), fake_pe(0x8664))
        cands = core.title_candidates([root], title, {})
        self.assertEqual(cands, [strong, weak])

    def test_at_most_five(self):
        root = self.p("root")
        for i in range(7):
            write(self.p("root", "魔法少女クエスト その%d" % i, "game.exe"),
                  fake_pe(0x8664))
        cands = core.title_candidates([root], "魔法少女クエスト", {})
        self.assertEqual(len(cands), 5)
        # All seven are whole-title matches of equal strength,
        # so the cap keeps the first five in scan (name) order.
        self.assertEqual(cands[0], self.p("root", "魔法少女クエスト その0"))
        self.assertEqual(cands[-1], self.p("root", "魔法少女クエスト その4"))


class TestFindLaunch(FixtureBase):
    def test_excludes_installers(self):
        d = self.p("g1")
        write(os.path.join(d, "unins000.exe"), fake_pe(0x8664))
        write(os.path.join(d, "setup.exe"), fake_pe(0x8664))
        write(os.path.join(d, "Game.exe"), fake_pe(0x14C))
        kind, path = core.find_launch(d)
        self.assertEqual((kind, os.path.basename(path)), ("exe", "Game.exe"))

    def test_shallowest_wins(self):
        d = self.p("g2")
        write(os.path.join(d, "root.exe"), fake_pe(0x8664))
        write(os.path.join(d, "sub", "deep.exe"), fake_pe(0x8664))
        kind, path = core.find_launch(d)
        self.assertEqual(os.path.basename(path), "root.exe")

    def test_64bit_preferred(self):
        d = self.p("g3")
        write(os.path.join(d, "big32.exe"), fake_pe(0x14C) + b"x" * 4096)
        write(os.path.join(d, "small64.exe"), fake_pe(0x8664))
        kind, path = core.find_launch(d)
        self.assertEqual(os.path.basename(path), "small64.exe")

    def test_unity_marker(self):
        d = self.p("g4")
        write(os.path.join(d, "foo.exe"), fake_pe(0x8664))
        os.makedirs(os.path.join(d, "foo_Data"))
        write(os.path.join(d, "abar.exe"), fake_pe(0x8664) + b"x" * 4096)
        kind, path = core.find_launch(d)
        self.assertEqual(os.path.basename(path), "foo.exe")

    def test_known_name_beats_size(self):
        d = self.p("g5")
        write(os.path.join(d, "zzz.exe"), fake_pe(0x8664) + b"x" * 8192)
        write(os.path.join(d, "game.exe"), fake_pe(0x8664))
        kind, path = core.find_launch(d)
        self.assertEqual(os.path.basename(path), "game.exe")

    def test_html_fallback_and_excluded_only(self):
        d = self.p("g6")
        write(os.path.join(d, "config.exe"), fake_pe(0x8664))  # excluded word
        write(os.path.join(d, "index.html"), b"<html></html>")
        kind, path = core.find_launch(d)
        self.assertEqual((kind, os.path.basename(path)), ("html", "index.html"))

    def test_manual_wins_and_stale_manual_falls_through(self):
        d = self.p("g7")
        write(os.path.join(d, "game.exe"), fake_pe(0x8664))
        write(os.path.join(d, "special.exe"), fake_pe(0x8664))
        kind, path = core.find_launch(d, manual=os.path.join(d, "special.exe"))
        self.assertEqual(os.path.basename(path), "special.exe")
        kind, path = core.find_launch(d, manual=os.path.join(d, "gone.exe"))
        self.assertEqual(os.path.basename(path), "game.exe")

    def test_empty_folder(self):
        d = self.p("g8")
        os.makedirs(d)
        self.assertEqual(core.find_launch(d), ("none", None))
        self.assertEqual(core.find_launch(self.p("missing")), ("none", None))

    def test_pe_machine(self):
        f = self.p("pe.bin")
        write(f, fake_pe(0x8664))
        self.assertEqual(core.pe_machine(f), 0x8664)
        write(f, b"not a pe at all")
        self.assertEqual(core.pe_machine(f), None)


class TestFindLaunchDepth(FixtureBase):
    """The exe search reaches MAX_EXE_DEPTH (6) levels below the
    work folder and no deeper: depth here is the number of folder
    levels between the work folder and the exe (0 = the exe sits
    directly in the work folder)."""

    def build_chain(self, name, levels):
        """Work folder with the only exe `levels` folders deep;
        returns (work folder, exe path)."""
        work = self.p(name)
        exe = os.path.join(work, *["lv%d" % i for i in range(1, levels + 1)],
                           "game.exe")
        write(exe, fake_pe(0x8664))
        return work, exe

    def test_exes_at_depth_4_to_6_are_found(self):
        for depth in (4, 5, 6):
            work, exe = self.build_chain("exed%d" % depth, depth)
            kind, path = core.find_launch(work)
            self.assertEqual((kind, path), ("exe", exe), "depth %d" % depth)

    def test_depth_7_is_beyond_the_exe_search(self):
        work, exe = self.build_chain("exed7", 7)
        self.assertEqual(core.find_launch(work), ("none", None))


class TestBitnessAndCandidates(FixtureBase):
    def test_bitness_label(self):
        f64 = self.p("a64.exe")
        write(f64, fake_pe(0x8664))
        f32 = self.p("a32.exe")
        write(f32, fake_pe(0x14C))
        fbad = self.p("bad.exe")
        write(fbad, b"not a pe at all")
        self.assertEqual(core.bitness_label(f64), "64bit")
        self.assertEqual(core.bitness_label(f32), "32bit")
        self.assertEqual(core.bitness_label(fbad), "不明")
        self.assertEqual(core.bitness_label(self.p("missing.exe")), "不明")

    def test_candidates_rank_like_find_launch_and_skip_excluded(self):
        d = self.p("cand")
        write(os.path.join(d, "game.exe"), fake_pe(0x14C))
        write(os.path.join(d, "big64.exe"), fake_pe(0x8664) + b"x" * 8192)
        write(os.path.join(d, "setup.exe"), fake_pe(0x8664))  # excluded word
        write(os.path.join(d, "sub", "deep.exe"), fake_pe(0x8664))
        cands = core.launch_candidates(d)
        rels = [c["rel"] for c in cands]
        self.assertNotIn("setup.exe", rels)
        self.assertEqual(len(cands), 3)
        kind, auto = core.find_launch(d)
        self.assertEqual(kind, "exe")
        self.assertEqual(cands[0]["path"], auto)  # first = the auto pick
        by_rel = {c["rel"]: c for c in cands}
        self.assertEqual(by_rel["game.exe"]["bits"], "32bit")
        self.assertEqual(by_rel["big64.exe"]["bits"], "64bit")
        deep_rel = os.path.join("sub", "deep.exe")
        self.assertEqual(by_rel[deep_rel]["path"], os.path.join(d, "sub", "deep.exe"))

    def test_candidates_single_and_empty(self):
        d = self.p("one")
        write(os.path.join(d, "only.exe"), fake_pe(0x8664))
        cands = core.launch_candidates(d)
        self.assertEqual(len(cands), 1)  # a lone candidate is still listed
        self.assertEqual(cands[0]["rel"], "only.exe")
        self.assertEqual(cands[0]["bits"], "64bit")
        empty = self.p("empty")
        os.makedirs(empty)
        self.assertEqual(core.launch_candidates(empty), [])
        self.assertEqual(core.launch_candidates(self.p("missing")), [])

    def test_launch_summary(self):
        d = self.p("sum")
        write(os.path.join(d, "game.exe"), fake_pe(0x8664))
        write(os.path.join(d, "alt.exe"), fake_pe(0x14C))
        auto = core.launch_summary({"path": d})
        self.assertEqual(auto["kind"], "exe")
        self.assertEqual(auto["name"], "game.exe")
        self.assertEqual(auto["bits"], "64bit")
        self.assertFalse(auto["manual"])
        manual = core.launch_summary(
            {"path": d, "launch": os.path.join(d, "alt.exe")})
        self.assertEqual(manual["name"], "alt.exe")
        self.assertEqual(manual["bits"], "32bit")
        self.assertTrue(manual["manual"])
        stale = core.launch_summary(
            {"path": d, "launch": os.path.join(d, "gone.exe")})
        self.assertEqual(stale["name"], "game.exe")  # falls back to auto
        self.assertFalse(stale["manual"])
        none = core.launch_summary({"path": self.p("missing")})
        self.assertEqual(none["kind"], "none")
        self.assertIsNone(none["name"])
        self.assertIsNone(none["bits"])


class TestManualLaunchSetting(FixtureBase):
    """The admin window's hand-pick, at store level: set_launch
    persists, wins over the auto choice after a reload, and
    clear_launch restores the auto choice."""

    def test_set_and_clear_launch_roundtrip(self):
        os.environ[core.DATA_ENV] = self.p("data")
        folder = self.p("games", "RJ123456 x")
        write(os.path.join(folder, "game.exe"), fake_pe(0x8664))
        alt = os.path.join(folder, "alt.exe")
        write(alt, fake_pe(0x14C))
        store = core.LinkStore(core.default_data_dir())
        store.link("RJ123456", folder)
        kind, path = core.find_launch(folder, store.get("RJ123456").get("launch"))
        self.assertEqual(os.path.basename(path), "game.exe")  # auto first
        self.assertTrue(store.set_launch("RJ123456", alt))
        store.save()
        again = core.LinkStore(core.default_data_dir())
        again.load()
        self.assertEqual(again.get("RJ123456")["launch"], alt)
        kind, path = core.find_launch(folder, again.get("RJ123456").get("launch"))
        self.assertEqual(path, alt)  # the hand-pick beats the auto choice
        self.assertTrue(again.clear_launch("RJ123456"))
        self.assertNotIn("launch", again.get("RJ123456"))
        kind, path = core.find_launch(folder, again.get("RJ123456").get("launch"))
        self.assertEqual(os.path.basename(path), "game.exe")  # auto again
        self.assertFalse(again.set_launch("RJ000000", alt))   # not linked
        self.assertFalse(again.clear_launch("RJ000000"))


class TestRelink(FixtureBase):
    """Moving a work's folder: core.rebase_launch decides
    where a hand-picked launch file lives after the move, and
    LinkStore.relink applies the move — the pick follows when
    the same relative file exists in the new folder and is
    dropped (back to auto) when it does not."""

    def build(self):
        old = self.p("old", "RJ123456 Game")
        write(os.path.join(old, "game.exe"), fake_pe(0x8664))
        write(os.path.join(old, "sub", "special.exe"), fake_pe(0x14C))
        new = self.p("new", "RJ123456 Game")
        write(os.path.join(new, "game.exe"), fake_pe(0x8664))
        return old, new

    def test_rebase_launch(self):
        old, new = self.build()
        entry = {"path": old, "launch": os.path.join(old, "sub", "special.exe")}
        # The same relative file is not in the new folder yet.
        self.assertIsNone(core.rebase_launch(entry, new))
        write(os.path.join(new, "sub", "special.exe"), fake_pe(0x14C))
        self.assertEqual(core.rebase_launch(entry, new),
                         os.path.join(new, "sub", "special.exe"))
        # No pick / a pick outside the old folder never follows.
        self.assertIsNone(core.rebase_launch({"path": old}, new))
        outside = {"path": old, "launch": self.p("elsewhere.exe")}
        write(self.p("elsewhere.exe"), fake_pe(0x8664))
        self.assertIsNone(core.rebase_launch(outside, new))

    def test_relink_outcomes(self):
        os.environ[core.DATA_ENV] = self.p("data")
        old, new = self.build()
        store = core.LinkStore(core.default_data_dir())
        self.assertFalse(store.relink("RJ123456", new))  # not linked
        # No pick: plain move.
        store.link("RJ123456", old)
        self.assertEqual(store.relink("RJ123456", new), "none")
        self.assertEqual(store.get("RJ123456")["path"], new)
        # Pick whose twin exists in the new folder: kept, rebased.
        store.link("RJ123456", old,
                   launch=os.path.join(old, "sub", "special.exe"))
        write(os.path.join(new, "sub", "special.exe"), fake_pe(0x14C))
        self.assertEqual(store.relink("RJ123456", new), "kept")
        self.assertEqual(store.get("RJ123456")["launch"],
                         os.path.join(new, "sub", "special.exe"))
        # Pick with no twin in the new folder: cleared to auto.
        store.link("RJ123456", old,
                   launch=os.path.join(old, "sub", "special.exe"))
        bare = self.p("bare", "RJ123456 Game")
        write(os.path.join(bare, "game.exe"), fake_pe(0x8664))
        self.assertEqual(store.relink("RJ123456", bare), "cleared")
        self.assertNotIn("launch", store.get("RJ123456"))
        kind, path = core.find_launch(
            bare, store.get("RJ123456").get("launch"))
        self.assertEqual(os.path.basename(path), "game.exe")  # auto


class TestPerformLaunch(FixtureBase):
    def test_exe_spawned_with_own_cwd(self):
        calls = []
        ok = core.perform_launch(
            "exe", self.p("dir", "game.exe"),
            spawn=lambda argv, cwd: calls.append((argv, cwd)))
        self.assertTrue(ok)
        self.assertEqual(calls, [([self.p("dir", "game.exe")], self.p("dir"))])

    def test_html_opened_and_none_is_noop(self):
        opened = []
        self.assertTrue(core.perform_launch(
            "html", self.p("index.html"), open_file=opened.append))
        self.assertEqual(opened, [self.p("index.html")])
        self.assertFalse(core.perform_launch("none", None))


class TestStore(FixtureBase):
    def test_roundtrip_and_backup(self):
        os.environ[core.DATA_ENV] = self.p("data")
        store = core.LinkStore(core.default_data_dir())
        store.data["roots"] = [self.p("root1")]
        store.link("RJ123456", self.p("root1", "RJ123456 x"))
        store.save()
        again = core.LinkStore(core.default_data_dir())
        again.load()
        self.assertEqual(again.get("RJ123456")["path"], self.p("root1", "RJ123456 x"))
        again.link("RJ999999", self.p("elsewhere"))
        again.save()  # second save must leave one backup behind
        backups = os.listdir(self.p("data", "backups"))
        self.assertEqual(len(backups), 1)
        again.unlink("RJ123456")
        self.assertIsNone(again.get("RJ123456"))


class TestStoreRecovery(FixtureBase):
    """A damaged links.json must never stop the app from
    starting: newest usable backup wins, else an empty table,
    and the recovery is always reported via recovery_note."""

    def seed(self, main_bytes, backups):
        """backups: {folder_name: bytes} under data/backups/."""
        data_dir = self.p("data")
        os.makedirs(data_dir, exist_ok=True)
        if main_bytes is not None:
            write(os.path.join(data_dir, "links.json"), main_bytes)
        for name, blob in backups.items():
            write(os.path.join(data_dir, "backups", name, "links.json"), blob)
        return core.LinkStore(data_dir)

    @staticmethod
    def good(links):
        return json_bytes({"version": 1, "roots": [], "links": links})

    def test_valid_file_loads_without_note(self):
        store = self.seed(self.good({"RJ123456": {"path": "X"}}), {})
        store.load()
        self.assertEqual(store.get("RJ123456")["path"], "X")
        self.assertIsNone(store.recovery_note)

    def test_corrupt_main_recovers_from_backup(self):
        store = self.seed(b"{not json", {
            "20260101_120000": self.good({"RJ123456": {"path": "X"}}),
        })
        store.load()
        self.assertEqual(store.get("RJ123456")["path"], "X")
        self.assertIn("20260101_120000", store.recovery_note)
        # links.json itself is restored, so the next start is clean
        again = core.LinkStore(store.data_dir)
        again.load()
        self.assertEqual(again.get("RJ123456")["path"], "X")
        self.assertIsNone(again.recovery_note)

    def test_newest_corrupt_backup_is_skipped(self):
        store = self.seed(b"garbage", {
            "20260101_120000": self.good({"RJ111111": {"path": "old"}}),
            "20260202_120000": b"also garbage",
        })
        store.load()
        self.assertEqual(store.get("RJ111111")["path"], "old")
        self.assertIn("20260101_120000", store.recovery_note)

    def test_corrupt_main_and_no_backup_starts_empty(self):
        store = self.seed(b"\x00\xff broken", {})
        store.load()  # must not raise
        self.assertEqual(store.data["links"], {})
        self.assertIsNotNone(store.recovery_note)
        # The note says what to do next, not just what happened.
        self.assertIn("再読み込み", store.recovery_note)

    def test_corrupt_main_and_corrupt_backups_start_empty(self):
        store = self.seed(b"broken", {"20260101_120000": b"broken too"})
        store.load()
        self.assertEqual(store.data["links"], {})
        self.assertIsNotNone(store.recovery_note)

    def test_wrong_shape_counts_as_damaged(self):
        store = self.seed(b'["a", "list"]', {
            "20260101_120000": self.good({"RJ222222": {"path": "Y"}}),
        })
        store.load()
        self.assertEqual(store.get("RJ222222")["path"], "Y")
        self.assertIsNotNone(store.recovery_note)


class TestRescan(FixtureBase):
    """rescan() only ever ADDS links. An existing link — auto
    or hand-made, with or without a hand-picked launch file —
    is never re-pointed by a rescan, and a duplicated number
    stays unlinked (Posaki's hard rule, 2026-12-10)."""

    def make_store(self, roots):
        import nukiroku_launcher as app
        os.environ[core.DATA_ENV] = self.p("data")
        store = core.LinkStore(core.default_data_dir())
        store.data["roots"] = list(roots)
        return app, store

    def test_existing_auto_link_is_not_moved(self):
        root = self.p("root")
        write(self.p("root", "RJ111111 GameB", "game.exe"), fake_pe(0x8664))
        elsewhere = self.p("elsewhere", "RJ111111 GameA")
        write(os.path.join(elsewhere, "game.exe"), fake_pe(0x8664))
        app, store = self.make_store([root])
        store.link("RJ111111", elsewhere)  # auto-style link, no manual flag
        app.rescan(store)
        # The scan found GameB, but the existing link still
        # points at GameA: a rescan never re-points a work.
        self.assertEqual(store.get("RJ111111")["path"], elsewhere)

    def test_manual_link_and_launch_pick_survive(self):
        root = self.p("root")
        write(self.p("root", "RJ111111 GameB", "game.exe"), fake_pe(0x8664))
        mine = self.p("mine", "My Game")
        write(os.path.join(mine, "game.exe"), fake_pe(0x8664))
        pick = os.path.join(mine, "special.exe")
        write(pick, fake_pe(0x14C))
        app, store = self.make_store([root])
        store.link("RJ111111", mine, launch=pick)
        store.data["links"]["RJ111111"]["manual"] = True
        app.rescan(store)
        entry = store.get("RJ111111")
        self.assertEqual(entry["path"], mine)
        self.assertEqual(entry["launch"], pick)

    def test_new_works_are_added_and_duplicates_stay_unlinked(self):
        root = self.p("root")
        write(self.p("root", "RJ222222 New", "game.exe"), fake_pe(0x8664))
        write(self.p("root", "RJ333333 one", "game.exe"), fake_pe(0x8664))
        write(self.p("root", "RJ333333 two", "game.exe"), fake_pe(0x8664))
        app, store = self.make_store([root])
        stats = app.rescan(store)
        self.assertEqual(store.get("RJ222222")["path"],
                         self.p("root", "RJ222222 New"))
        self.assertIsNone(store.get("RJ333333"))
        self.assertEqual(len(stats["duplicates"]), 1)

    def test_dead_link_follows_a_single_candidate(self):
        root = self.p("root")
        new_home = self.p("root", "moved", "RJ111111 Game")
        write(os.path.join(new_home, "game.exe"), fake_pe(0x8664))
        app, store = self.make_store([root])
        store.link("RJ111111", self.p("gone", "RJ111111 Game"))  # moved away
        stats = app.rescan(store)
        self.assertEqual(store.get("RJ111111")["path"], new_home)
        self.assertEqual(stats["moved"],
                         [("RJ111111", self.p("gone", "RJ111111 Game"), new_home)])
        self.assertEqual(stats["unresolved"], [])

    def test_dead_link_with_multiple_candidates_is_unresolved(self):
        root = self.p("root")
        write(self.p("root", "RJ111111 one", "game.exe"), fake_pe(0x8664))
        write(self.p("root", "RJ111111 two", "game.exe"), fake_pe(0x8664))
        app, store = self.make_store([root])
        store.link("RJ111111", self.p("gone", "RJ111111 Game"))
        stats = app.rescan(store)
        # Not re-pointed at a guess: the dead path stays, and
        # the work is reported as unresolved.
        self.assertEqual(store.get("RJ111111")["path"],
                         self.p("gone", "RJ111111 Game"))
        self.assertEqual(stats["moved"], [])
        self.assertEqual(stats["unresolved"],
                         [("RJ111111", self.p("gone", "RJ111111 Game"))])

    def test_live_link_with_candidates_is_never_unresolved(self):
        root = self.p("root")
        write(self.p("root", "RJ111111 one", "game.exe"), fake_pe(0x8664))
        write(self.p("root", "RJ111111 two", "game.exe"), fake_pe(0x8664))
        home = self.p("home", "RJ111111 Game")
        write(os.path.join(home, "game.exe"), fake_pe(0x8664))
        app, store = self.make_store([root])
        store.link("RJ111111", home)  # folder still exists
        stats = app.rescan(store)
        self.assertEqual(store.get("RJ111111")["path"], home)
        self.assertEqual(stats["moved"], [])
        self.assertEqual(stats["unresolved"], [])

    def test_stats_record_newly_linked_and_total(self):
        # The completion dialog names the works THIS run
        # linked, so rescan records them in stats["newly"],
        # plus the table size afterwards in stats["total"].
        root = self.p("root")
        write(self.p("root", "RJ111111 A", "game.exe"), fake_pe(0x8664))
        write(self.p("root", "RJ222222 B", "game.exe"), fake_pe(0x8664))
        app, store = self.make_store([root])
        store.link("RJ111111", self.p("root", "RJ111111 A"))  # already in
        stats = app.rescan(store)
        self.assertEqual(stats["newly"], ["RJ222222"])
        self.assertEqual(stats["total"], 2)
        stats = app.rescan(store)  # second run links nothing new
        self.assertEqual(stats["newly"], [])
        self.assertEqual(stats["total"], 2)



class TestAdminHint(unittest.TestCase):
    """ADMIN_HINT — the admin window's always-visible note.
    Numberless folders cannot be matched automatically, and
    the way to register them (press the tile's play button,
    pick the folder once) must be visible without opening
    the rescan dialog (Posaki, 2026-12-10)."""

    def test_hint_explains_numberless_registration(self):
        import nukiroku_launcher as app
        text = app.ADMIN_HINT
        self.assertIn("フォルダ名に作品番号が無い作品", text)
        self.assertIn("再生", text)
        self.assertIn("ボタンを押してフォルダを選ぶと登録", text)
        self.assertIn("次からはそのまま起動", text)

class TestLastScan(FixtureBase):
    """last_scan — the rescan counts the admin window keeps
    showing after the dialog closes (Posaki, 2026-12-10).
    Display state only: a missing or malformed value must
    never make the link table unreadable."""

    def test_record_scan_roundtrip(self):
        os.environ[core.DATA_ENV] = self.p("data")
        store = core.LinkStore(core.default_data_dir())
        store.link("RJ123456", self.p("root", "RJ123456 x"))
        store.record_scan({"unmatched": 243, "archives": 2})
        store.save()
        again = core.LinkStore(core.default_data_dir())
        again.load()
        self.assertEqual(again.data["last_scan"]["unmatched"], 243)
        self.assertEqual(again.data["last_scan"]["archives"], 2)
        self.assertTrue(again.data["last_scan"]["at"])
        self.assertIsNotNone(again.get("RJ123456"))

    def test_old_file_without_last_scan_loads_as_none(self):
        data_dir = self.p("data")
        os.makedirs(data_dir, exist_ok=True)
        write(os.path.join(data_dir, "links.json"), json_bytes(
            {"version": 1, "roots": [], "links": {"RJ123456": {"path": "X"}}}))
        store = core.LinkStore(data_dir)
        store.load()
        self.assertIsNone(store.data["last_scan"])
        self.assertEqual(store.get("RJ123456")["path"], "X")
        self.assertIsNone(store.recovery_note)

    def test_malformed_last_scan_is_ignored_not_fatal(self):
        data_dir = self.p("data")
        os.makedirs(data_dir, exist_ok=True)
        for bad in ("243", {"unmatched": "many"}, {"unmatched": -1},
                    {"archives": 1}, ["x"]):
            write(os.path.join(data_dir, "links.json"), json_bytes(
                {"version": 1, "roots": [], "last_scan": bad,
                 "links": {"RJ123456": {"path": "X"}}}))
            store = core.LinkStore(data_dir)
            store.load()
            self.assertIsNone(store.data["last_scan"], repr(bad))
            self.assertEqual(store.get("RJ123456")["path"], "X")
            self.assertIsNone(store.recovery_note)

    def test_rescan_records_counts(self):
        import nukiroku_launcher as app
        root = self.p("root")
        write(self.p("root", "RJ111111 Game", "game.exe"), fake_pe(0x8664))
        write(self.p("root", "Numberless Game", "game.exe"), fake_pe(0x8664))
        os.environ[core.DATA_ENV] = self.p("data")
        store = core.LinkStore(core.default_data_dir())
        store.data["roots"] = [root]
        app.rescan(store)
        self.assertEqual(store.data["last_scan"]["unmatched"], 1)
        again = core.LinkStore(core.default_data_dir())
        again.load()
        self.assertEqual(again.data["last_scan"]["unmatched"], 1)


class TestStatusAndNextStep(FixtureBase):
    """status_text / next_step — the admin window's
    always-visible state and single emphasised button.
    Before any rescan the numberless count is unknown and
    must say so, never guess (first-time review)."""

    def make_store(self, roots=(), links=0, last_scan=None):
        store = core.LinkStore(self.p("data"))
        store.data["roots"] = list(roots)
        for i in range(links):
            store.link("RJ%06d" % (100000 + i), self.p("root", "x"))
        store.data["last_scan"] = last_scan
        return store

    def test_status_counts_and_hint(self):
        import nukiroku_launcher as app
        store = self.make_store(
            roots=["/r"], links=3,
            last_scan={"unmatched": 243, "archives": 0, "at": "2026-12-10 21:00"})
        text = app.status_text(store)
        self.assertIn("すぐ起動できる作品：3件", text)
        self.assertIn("番号が無いフォルダ：243件", text)
        self.assertIn("再生", text)
        self.assertIn("ボタンを押してフォルダを選ぶと登録", text)

    def test_status_without_numberless_omits_hint(self):
        import nukiroku_launcher as app
        store = self.make_store(
            roots=["/r"], links=3,
            last_scan={"unmatched": 0, "archives": 0, "at": "2026-12-10 21:00"})
        text = app.status_text(store)
        self.assertIn("番号が無いフォルダ：0件", text)
        self.assertNotIn("フォルダを選ぶと登録", text)

    def test_status_before_first_rescan_says_unknown(self):
        import nukiroku_launcher as app
        store = self.make_store(roots=["/r"], links=0)
        text = app.status_text(store)
        self.assertIn("すぐ起動できる作品：0件", text)
        self.assertIn("「再読み込み」を押すと分かります", text)
        self.assertNotIn("番号が無いフォルダ：", text)

    def test_next_step_transitions(self):
        import nukiroku_launcher as app
        empty = self.make_store()
        self.assertEqual(app.next_step(empty)[0], "add")
        rooted = self.make_store(roots=["/r"])
        self.assertEqual(app.next_step(rooted)[0], "rescan")
        scanned = self.make_store(
            roots=["/r"],
            last_scan={"unmatched": 1, "archives": 0, "at": "2026-12-10 21:00"})
        self.assertEqual(app.next_step(scanned)[0], "site")
        # A root added after the last rescan sends the user
        # back to 再読み込み so the counts cover it.
        self.assertEqual(app.next_step(scanned, scan_dirty=True)[0], "rescan")
        for store in (empty, rooted, scanned):
            self.assertTrue(app.next_step(store)[1])


class TestRemoveRegistration(unittest.TestCase):
    """remove_registration — the in-app 連携を解除する.
    Never raises; failure is reported, not fatal."""

    def test_success(self):
        import nukiroku_launcher as app
        called = []
        ok, err = app.remove_registration(delete=lambda: called.append(1))
        self.assertTrue(ok)
        self.assertIsNone(err)
        self.assertEqual(called, [1])

    def test_failure_is_reported(self):
        import nukiroku_launcher as app

        def boom():
            raise OSError("denied")

        ok, err = app.remove_registration(delete=boom)
        self.assertFalse(ok)
        self.assertIn("denied", err)

    def test_no_winreg_is_reported(self):
        import nukiroku_launcher as app

        def no_winreg():
            raise ImportError("winreg")

        ok, err = app.remove_registration(delete=no_winreg)
        self.assertFalse(ok)
        self.assertIn("Windows", err)


class TestRescanMessage(unittest.TestCase):
    """rescan_message() — the 再読み込み完了 dialog text. It
    must state results and next actions in plain words, and
    leave out anything with nothing to report: a bare row of
    counts left the user not knowing what to do next
    (Posaki, 2026-12-10)."""

    def stats(self, **kw):
        base = {"matched": 0, "unmatched": 0, "archives": 0,
                "duplicates": [], "truncated": False,
                "moved": [], "unresolved": [], "newly": [], "total": 0}
        base.update(kw)
        return base

    def message(self, **kw):
        import nukiroku_launcher as app
        return app.rescan_message(self.stats(**kw))

    def test_newly_linked_works_are_named_with_next_action(self):
        text = self.message(newly=["RJ222222", "RJ111111"], total=5)
        self.assertIn("新しく 2 件の作品を登録しました", text)
        self.assertIn("RJ111111", text)
        self.assertIn("RJ222222", text)
        self.assertIn("再生ボタン", text)  # what the user does next
        self.assertIn("合計 5 件", text)
        # Nothing else to report: no leftover count sections.
        self.assertNotIn("圧縮ファイル", text)
        self.assertNotIn("自動で対応付け：", text)

    def test_many_newly_linked_are_capped(self):
        ids = ["RJ%06d" % n for n in range(1, 9)]  # 8 works
        text = self.message(newly=ids, total=8)
        self.assertIn("新しく 8 件", text)
        self.assertIn("ほか3件", text)
        self.assertNotIn("RJ000006", text)  # beyond the first five

    def test_quiet_run_has_no_issue_sections(self):
        text = self.message(total=3)
        self.assertIn("新しく登録された作品はありませんでした", text)
        self.assertIn("合計 3 件", text)
        self.assertNotIn("圧縮ファイル", text)
        self.assertNotIn("複数", text)
        self.assertNotIn("上限", text)

    def test_unmatched_folders_explain_and_guide(self):
        text = self.message(unmatched=243, total=3)
        self.assertIn("243 件", text)
        # What these folders are, in plain words…
        self.assertIn("フォルダ名に作品番号", text)
        self.assertIn("自動では分かりませんでした", text)
        # …and what to do: press the work's play button and
        # pick the folder while looking at thumbnail/candidates.
        self.assertIn("再生ボタンを押してください", text)
        self.assertIn("サムネイルとタイトル候補", text)

    def test_archives_say_to_unzip_first(self):
        text = self.message(archives=2, total=3)
        self.assertIn("圧縮ファイルのままの作品：2 件", text)
        self.assertIn("解凍してフォルダにしてから", text)

    def test_duplicates_stay_unlinked_and_say_how_to_link(self):
        text = self.message(
            duplicates=[("RJ333333", "a", "b"), ("RJ333333", "a", "c")],
            total=3)
        self.assertIn("RJ333333", text)
        self.assertIn("間違ったゲームに結び付けないよう", text)
        self.assertIn("登録せずに残しました", text)
        self.assertIn("フォルダを選んで登録できます", text)

    def test_moved_and_unresolved(self):
        text = self.message(
            moved=[("RJ111111", "old", "new")],
            unresolved=[("RJ222222", "gone")], total=3)
        self.assertIn("付け替えました：RJ111111", text)
        self.assertIn("保存先フォルダが無くなった作品があります：RJ222222",
                      text)
        self.assertIn("フォルダを選び直す", text)

    def test_truncated_warns_plainly_with_next_action(self):
        text = self.message(truncated=True, total=3)
        self.assertIn("上限（300,000 件）", text)
        self.assertIn("途中で探すのをやめました", text)
        self.assertIn("保存先フォルダを分けて登録すると", text)

    def test_id_list_helper(self):
        import nukiroku_launcher as app
        self.assertEqual(app._id_list(["RJ222222", "RJ111111"]),
                         "RJ111111、RJ222222")
        self.assertEqual(app._id_list(["RJ111111", "RJ111111"]), "RJ111111")
        ids = ["RJ%06d" % n for n in range(1, 8)]
        self.assertTrue(app._id_list(ids).endswith("ほか2件"))


class TestRegistrationText(unittest.TestCase):
    """registration_text() — the admin window's status line.
    It must not lean on the word プロトコル: it says what the
    registration is for and what to press."""

    def text(self, **report):
        import nukiroku_launcher as app
        base = {"status": "current", "registered": "C:\\app\\N.exe",
                "current": "C:\\app\\N.exe", "acted": None, "error": None}
        base.update(report)
        return app.registration_text(base)

    def test_no_jargon_and_next_action_present(self):
        for report in ({"status": "current"},
                       {"status": "current", "acted": "registered"},
                       {"status": "current", "acted": "repaired"},
                       {"status": "other"},
                       {"status": "dangling"},
                       {"status": "unregistered"},
                       {"error": "boom"}):
            text = self.text(**report)
            self.assertNotIn("プロトコル", text)
            self.assertIn("再生ボタンとの連携", text)
        self.assertIn("再登録する", self.text(status="dangling"))
        self.assertIn("再登録する", self.text(status="unregistered"))
        self.assertIn("自動で設定しました",
                      self.text(status="current", acted="registered"))


class TestLaunchWork(FixtureBase):
    def test_lazy_link_then_launch(self):
        import nukiroku_launcher as app
        os.environ[core.DATA_ENV] = self.p("data")
        game_dir = self.p("games", "My Game")
        write(os.path.join(game_dir, "game.exe"), fake_pe(0x8664))
        store = core.LinkStore(core.default_data_dir())
        store.load()
        launched = []
        orig = core.perform_launch
        core.perform_launch = lambda kind, path, **kw: launched.append((kind, path)) or True
        try:
            result = app.launch_work("RJ123456", store, ask_folder=lambda wid: game_dir)
        finally:
            core.perform_launch = orig
        self.assertEqual(result, "launched")
        self.assertEqual(launched, [("exe", os.path.join(game_dir, "game.exe"))])
        self.assertEqual(store.get("RJ123456")["path"], game_dir)
        self.assertTrue(store.get("RJ123456").get("manual"))

    def test_cancel_and_not_found(self):
        import nukiroku_launcher as app
        os.environ[core.DATA_ENV] = self.p("data")
        store = core.LinkStore(core.default_data_dir())
        store.load()
        self.assertEqual(app.launch_work("RJ123456", store, ask_folder=lambda wid: None),
                         "cancelled")
        self.assertEqual(app.launch_work("RJ123456", store), "not-found")


class TestThumbnailImage(unittest.TestCase):
    """Thumbnail decoding for the lazy-link dialog: Pillow
    (JPEG-capable) when available, Tk-native PNG/GIF as the
    fallback, and a clean None when neither can show it."""

    @staticmethod
    def _pil_bytes(fmt, size=(8, 6)):
        import io

        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", size, (200, 40, 40)).save(buf, fmt)
        return buf.getvalue()

    def test_jpeg_decodes_via_pillow(self):
        import nukiroku_launcher as app

        if not app.pil_available():
            self.skipTest("Pillow not installed in this environment")
        data = self._pil_bytes("JPEG", (320, 240))
        self.assertIsNone(app.tk_native_format(data))  # Tk alone cannot
        img = app.pil_decode(data)
        self.assertEqual(img.format, "JPEG")
        self.assertEqual(img.size, (320, 240))
        self.assertEqual(app.thumbnail_route(data), "pil")

    def test_fallback_route_without_pillow(self):
        import nukiroku_launcher as app

        orig = app.pil_available
        app.pil_available = lambda: False
        try:
            png = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
            gif = b"GIF89a" + b"\x00" * 32
            jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 32
            self.assertEqual(app.tk_native_format(png), "png")
            self.assertEqual(app.tk_native_format(gif), "gif")
            self.assertIsNone(app.tk_native_format(jpeg))
            self.assertEqual(app.thumbnail_route(png), "tk")
            self.assertEqual(app.thumbnail_route(gif), "tk")
            # JPEG with no Pillow: no route — dialog runs imageless.
            self.assertIsNone(app.thumbnail_route(jpeg))
            self.assertIsNone(app.thumbnail_route(b""))
            self.assertIsNone(app.thumbnail_route(None))
        finally:
            app.pil_available = orig

    def test_pil_decode_rejects_garbage(self):
        import nukiroku_launcher as app

        if not app.pil_available():
            self.skipTest("Pillow not installed in this environment")
        with self.assertRaises(Exception):
            app.pil_decode(b"this is not an image")


class TestRegistration(unittest.TestCase):
    """Pure registration logic (core): the open-command string,
    the exe path read back out of it, and the status of the
    registration against the running exe. No registry is ever
    touched — paths are plain strings, existence is injected."""

    EXE = r"C:\Users\me\Nukiroku Launcher\NukirokuLauncher.exe"

    def test_open_command_roundtrip(self):
        cmd = core.protocol_open_command(self.EXE)
        self.assertEqual(cmd, '"%s" "%%1"' % self.EXE)
        self.assertEqual(core.parse_open_command_exe(cmd), self.EXE)

    def test_parse_open_command_variants(self):
        parse = core.parse_open_command_exe
        self.assertEqual(parse(r'"C:\app\NukirokuLauncher.exe"'), r"C:\app\NukirokuLauncher.exe")
        self.assertEqual(parse(r"C:\app\NukirokuLauncher.exe %1"), r"C:\app\NukirokuLauncher.exe")
        self.assertEqual(parse(r'C:\app\NukirokuLauncher.exe "%1"'), r"C:\app\NukirokuLauncher.exe")
        self.assertIsNone(parse(None))
        self.assertIsNone(parse(""))
        self.assertIsNone(parse("   "))
        self.assertIsNone(parse('""'))

    def test_status_unregistered(self):
        self.assertEqual(core.registration_status(None, self.EXE), "unregistered")
        self.assertEqual(core.registration_status("", self.EXE), "unregistered")

    def test_status_current_ignores_case_and_separators(self):
        self.assertEqual(core.registration_status(self.EXE, self.EXE), "current")
        other_spelling = self.EXE.replace("\\", "/").lower()
        self.assertEqual(core.registration_status(other_spelling, self.EXE), "current")

    def test_status_dangling_and_other(self):
        gone = r"D:\old\NukirokuLauncher.exe"
        self.assertEqual(
            core.registration_status(gone, self.EXE, exists=lambda p: False),
            "dangling")
        self.assertEqual(
            core.registration_status(gone, self.EXE, exists=lambda p: True),
            "other")

    def test_action_only_registers_absent_or_dangling(self):
        self.assertEqual(core.registration_action("unregistered"), "register")
        self.assertEqual(core.registration_action("dangling"), "register")
        self.assertEqual(core.registration_action("current"), "none")
        self.assertEqual(core.registration_action("other"), "none")


class TestEnsureRegistration(FixtureBase):
    """ensure_registration (shell) with injected registry
    read/write: the write happens exactly when the status is
    unregistered or dangling, never when a current or another
    live exe owns the registration, and a failed write is
    reported — never raised."""

    EXE = r"C:\apps\NukirokuLauncher.exe"
    GONE = r"D:\old place\NukirokuLauncher.exe"

    def run_ensure(self, registered, exists_hit, write_result=(True, None)):
        import nukiroku_launcher as app
        calls = []

        def fake_write(path):
            calls.append(path)
            return write_result

        report = app.ensure_registration(
            exe_path=self.EXE,
            read=lambda: registered,
            write=fake_write,
            exists=lambda p: exists_hit)
        return report, calls

    def test_unregistered_registers_this_exe(self):
        report, calls = self.run_ensure(None, exists_hit=False)
        self.assertEqual(calls, [self.EXE])
        self.assertEqual(report["acted"], "registered")
        self.assertEqual(report["status"], "current")
        self.assertEqual(report["registered"], self.EXE)
        self.assertIsNone(report["error"])

    def test_current_is_left_alone(self):
        report, calls = self.run_ensure(self.EXE, exists_hit=True)
        self.assertEqual(calls, [])
        self.assertEqual(report["status"], "current")
        self.assertIsNone(report["acted"])

    def test_dangling_is_repaired(self):
        report, calls = self.run_ensure(self.GONE, exists_hit=False)
        self.assertEqual(calls, [self.EXE])
        self.assertEqual(report["acted"], "repaired")
        self.assertEqual(report["status"], "current")

    def test_other_live_exe_is_never_stolen(self):
        report, calls = self.run_ensure(self.GONE, exists_hit=True)
        self.assertEqual(calls, [])
        self.assertEqual(report["status"], "other")
        self.assertEqual(report["registered"], self.GONE)
        self.assertIsNone(report["acted"])

    def test_failed_write_is_reported_not_raised(self):
        report, calls = self.run_ensure(None, exists_hit=False,
                                        write_result=(False, "access denied"))
        self.assertEqual(calls, [self.EXE])
        self.assertEqual(report["error"], "access denied")
        self.assertEqual(report["status"], "unregistered")
        self.assertIsNone(report["acted"])

    def test_protocol_launch_never_touches_registration(self):
        import nukiroku_launcher as app
        os.environ[core.DATA_ENV] = self.p("data")
        game_dir = self.p("games", "My Game")
        write(os.path.join(game_dir, "game.exe"), fake_pe(0x8664))
        store = core.LinkStore(core.default_data_dir())
        store.link("RJ123456", game_dir)
        store.save()
        touched = []
        orig_ensure, orig_launch = app.ensure_registration, core.perform_launch
        app.ensure_registration = lambda *a, **kw: touched.append(1)
        core.perform_launch = lambda kind, path, **kw: True
        try:
            rc = app.main(["NukirokuLauncher.exe",
                           "nukiroku://launch/RJ123456"])
        finally:
            app.ensure_registration, core.perform_launch = orig_ensure, orig_launch
        self.assertEqual(rc, 0)
        self.assertEqual(touched, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
