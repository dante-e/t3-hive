"""Claims: teammates divide the work, first come, first served."""
from concurrent.futures import ThreadPoolExecutor
import time
from unittest.mock import patch

import hive_claims
from hive_claims import names_in
import hive_share
from hive_state import write_json
from test_share import Sharing as Base


class Claims(Base):
    def setUp(self):
        super().setUp()
        write_json(self.root / ".hive/automatic.json", {"claims": True})

    def reserve(self, who, names="", drop=""):
        return hive_share.reserve(names, drop, current=who, path=self.path, root=self.root)

    def test_names(self):
        self.assertEqual(names_in("r_08, r_09 r_10 and Retry.py."), ["r_08", "r_09", "r_10", "retry.py"])
        self.assertEqual(names_in("b_2, which reads a_4"), ["b_2"])
        self.assertEqual(names_in("the login form, src/a.py", True), ["the login form", "src/a.py"])
        self.assertEqual(names_in("", True), [])

    def test_ranges(self):
        self.assertEqual(names_in("r_01..r_03"), ["r_01", "r_02", "r_03"])
        self.assertEqual(names_in("r_08 to r_10, r_2-r_3"), ["r_08", "r_09", "r_10", "r_2", "r_3"])
        self.assertEqual(names_in("2024-12, r_5..r_2, a-1"), ["2024-12", "r_5..r_2", "a-1"])

    def test_the_owner_hears_that_teammates_wait(self):
        self.reserve("ann", "a_1 a_2 a_3")
        self.assertIn("Nothing on that yet", self.look("bob", "a_3"))
        self.assertIn("1 teammate waits for a_3, which is yours. Do it first.", self.share("ann", "a_1", "legs is 1", next="a_2"))
        self.look("cat", "a_3 and a_9")
        self.assertIn("2 teammates wait for a_3", self.share("ann", "a_2", "legs is 2"))
        self.assertNotIn("wait", self.share("ann", "a_3", "legs is 3"))

    def test_what_others_wait_for_is_taken_first(self):
        self.look("bob", "a_9")
        self.assertIn("Yours now: a_9, a_1, a_2.", self.reserve("ann", "a_1 a_2 a_3 a_9"))

    def test_a_long_question_is_not_waiting(self):
        self.reserve("ann", "a_1")
        self.look("bob", "a_1 a_2 a_3 a_4 a_5 a_6")
        self.assertNotIn("wait", self.look("ann", "b_1"))

    def test_an_agent_without_work_takes_over_what_a_teammate_has_not_come_to(self):
        self.reserve("ann", "a_1 a_2 a_3")
        text = self.reserve("bob", "a_1 a_2 a_3")
        self.assertIn("Yours now: a_3.", text)
        self.assertIn("Taken, so leave them: a_1 (", text)
        self.assertNotIn("a_3 (", text)
        text = self.share("ann", "a_1", "legs is 1", next="a_2 a_3")
        self.assertIn("took over a_3", text)
        self.assertIn("Yours now: a_2.", text)
        self.assertNotIn("took over", self.look("ann", "b_1"))
        self.assertNotIn("Yours", self.reserve("cat", "a_2 a_3"))  # Nobody loses the only thing they have.

    def test_dropping_proven_work_does_not_offer_it_again(self):
        self.reserve("ann", "a_1 a_2")
        self.share("ann", "a_1..a_2", "both on when legs is 1")
        self.reserve("ann", "a_3", drop="a_1 a_2")
        text = self.reserve("bob", "a_1 a_2 b_1")
        self.assertIn("Yours now: b_1.", text)
        self.assertRegex(text, r"Already finished: a_1 \(.+\), a_2 \(")

    def test_first_come_first_served(self):
        self.assertIn("Yours now: r_1x, r_2x, r_3x.", self.reserve("ann", "r_1x, r_2x, r_3x, r_4x"))
        text = self.reserve("bob", "r_1x")
        self.assertRegex(text, r"Taken, so leave them: r_1x \(.+, \d+s ago\)")
        self.assertNotIn("Yours", text)
        self.assertIn("Nobody has these yet: r_4x", text)  # Free work comes before taking something over.
        self.assertIn("Yours now: r_4x.", self.reserve("bob", "r_4x"))

    def test_at_most_three_unfinished(self):
        text = self.reserve("ann", "a_1 a_2 a_3 a_4 a_5")
        self.assertIn("Not reserved, since 3 at a time is the most: a_4, a_5", text)
        text = self.share("ann", "a_1", "on when legs is 1", next="a_2 a_3 a_4")
        self.assertIn("Yours now: a_2, a_3, a_4.", text)
        self.assertIn("Already finished: a_1 (", self.reserve("bob", "a_1"))

    def test_proven_work_makes_room_even_without_next(self):
        self.reserve("ann", "a_1 a_2 a_3")
        self.share("ann", "a_1", "on when legs is 1")
        self.assertIn("Yours now: a_2, a_3, a_4.", self.reserve("ann", "a_4"))
        self.assertIn("Already finished: a_1 (", self.look("bob", next="a_1"))

    def test_its_owner_can_open_finished_work_again(self):
        self.reserve("ann", "a_1")
        text = self.share("ann", "a_1", "legs is 1, but not tested yet", next="a_2")
        self.assertIn("a_1 is finished. If a step is left", text)
        self.assertIn("Already finished: a_1", self.reserve("bob", "a_1"))
        self.assertIn("Yours now: a_1, a_2", self.reserve("ann", "a_1"))
        self.assertIn("Taken, so leave them: a_1", self.reserve("cat", "a_1 a_2 a_3"))
        self.look("bob", "a_1")
        self.assertIn("waits for a_1", self.look("ann", "b_1"))
        self.assertIn("a_1 is finished", self.share("ann", "a_1", "legs is 1, tested", next="a_2"))
        self.assertIn("Already finished: a_1", self.reserve("bob", "a_1"))

    def test_a_plan_does_not_open_finished_work_again(self):
        self.reserve("ann", "a_1 a_2")
        self.share("ann", "a_1", "legs is 1", next="a_2")
        text = self.share("ann", "a_2", "legs is 2", next="a_1")  # In a race an agent named what it had just finished.
        self.assertIn("Already finished: a_1 (you)", text)
        self.assertNotIn("Yours now", text)
        self.assertNotIn("not done", self.reserve("ann", ""))

    def test_a_passing_fact_does_not_finish_the_subject(self):
        self.share("ann", "upload.py", "times out over 8 MB", next="retry.py")
        text = self.reserve("bob", "upload.py")
        self.assertIn("Yours now: upload.py", text)
        self.assertIn("already proved something about upload.py", text)
        self.assertIn("times out over 8 MB", text)

    def test_dead_ends_and_drops_are_free_again(self):
        self.reserve("ann", "a_1 a_2 a_3")
        self.share("ann", "a_1", "no rule fits", "dead-end", next="a_2")
        self.reserve("ann", "", drop="a_3")
        self.assertIn("Yours now: a_1, a_3.", self.reserve("bob", "a_1 a_2 a_3"))

    def test_an_agent_that_stopped_gives_back_what_it_did_not_finish(self):
        self.reserve("ann", "a_1 a_2")
        self.share("ann", "a_1", "on when legs is 1")
        self.sql("UPDATE _t_runs SET status='completed',completed_at=12 WHERE thread_id='ann'")
        text = self.reserve("bob", "a_1 a_2")
        self.assertIn("Yours now: a_2.", text)
        self.assertIn("Already finished: a_1 (", text)

    def test_a_silent_agent_loses_its_claims(self):
        self.reserve("ann", "a_1")
        later = time.time() + hive_claims.SILENT + 5
        with patch.object(hive_share.time, "time", lambda: later):
            self.assertIn("Yours now: a_1", self.reserve("bob", "a_1"))

    def later(self, seconds):
        start = time.time()
        return patch.object(hive_share.time, "time", lambda: start + seconds)

    def stop(self, who):
        self.sql("UPDATE _t_runs SET status='completed',completed_at=12 WHERE thread_id=?", (who,))

    def test_a_question_says_who_is_really_on_it(self):
        self.reserve("ann", "a_1 a_2 a_3 a_4")
        self.share("cat", "b_1", "legs is 1", next="b_2")
        text = self.look("bob", "a_1")
        self.assertIn("is on a_1, for 0s now.\nDon't wait for that.", text)
        self.assertIn("Nobody has taken a_9. If you need it, hive_claim it.", self.look("bob", "a_9"))
        self.assertNotIn("Nobody has taken", self.look("bob", "b_1"))

    def test_a_teammate_may_try_what_others_wait_for(self):
        self.reserve("ann", "a_1 a_2")
        self.reserve("bob", "b_1 b_2")
        self.assertIn("Taken, so leave them: a_1", self.reserve("bob", "a_1"))
        with self.later(130):
            self.assertIn("hive_claim it and try it too", self.look("bob", "a_1"))
            self.assertIn("Try a_1 too: ", self.reserve("bob", "a_1"))
            self.assertIn("Taken, so leave them: a_1", self.reserve("cat", "a_1 c_1"))  # One helper is enough.
            self.assertIn("tries a_1 too", self.look("ann", "c_1"))
        with self.later(140):
            self.share("bob", "a_1", "legs is 1", next="b_1")
            self.assertIn("finished a_1, so stop", self.share("ann", "a_2", "legs is 2", next="a_3"))
            self.assertNotIn("a_1, so stop", self.look("ann", "c_1"))
            self.assertIn("Already finished: a_1", self.reserve("cat", "a_1"))

    def test_the_helper_hears_that_the_owner_was_first(self):
        self.reserve("ann", "a_1")
        self.look("bob", "a_1")
        with self.later(130):
            self.assertIn("Try a_1 too", self.reserve("bob", "a_1"))
            self.share("ann", "a_1", "legs is 1", next="a_2")
            self.assertIn("finished a_1, so stop", self.look("bob", "c_1"))
            self.assertNotIn("a_1, so stop", self.look("bob", "c_1"))

    def test_a_helper_goes_on_when_the_owner_leaves(self):
        self.reserve("ann", "a_1")
        self.look("bob", "a_1")
        with self.later(130):
            self.reserve("bob", "a_1")
            self.stop("ann")
            self.assertIn("Yours now: a_1.", self.reserve("bob"))
            self.assertIn("Taken, so leave them: a_1", self.reserve("cat", "a_1"))

    def test_nobody_jumps_in_without_somebody_waiting(self):
        self.reserve("ann", "a_1")
        with self.later(130):
            self.assertIn("Taken, so leave them: a_1", self.share("bob", "b_1", "legs is 1", next="a_1 b_2"))

    def test_patience_follows_the_pace_of_the_team(self):
        known = {f"a_{i}": {"ann": 100 * i} for i in range(1, 6)}
        rows = {n: ("ann", 1, who["ann"] - 200) for n, who in known.items()}
        self.assertEqual(hive_claims.patience(rows, known), 400)
        self.assertEqual(hive_claims.patience({}, {}), 120)
        self.assertEqual(hive_claims.patience({n: ("ann", 1, w["ann"] - 1) for n, w in known.items()}, known), 60)

    def test_before_stopping_an_agent_gets_what_is_left(self):
        self.reserve("ann", "a_1 a_2 a_3 a_4 a_5")
        text = self.reserve("bob")
        self.assertIn("Yours now: a_4.", text)
        self.assertIn("Nobody had it", text)
        self.assertIn("Nobody has these yet: a_5", text)
        self.assertIn("You are not done with that.", self.reserve("bob"))
        self.share("bob", "a_4", "legs is 4")
        self.assertIn("Yours now: a_5.", self.reserve("bob"))
        self.share("bob", "a_5", "legs is 5")
        self.assertIn("moved a_3 from", self.reserve("bob"))

    def test_two_agents_cannot_leave_the_same_thing_to_each_other(self):
        """Race 5 of 31 December: ann and bob both had r_19 in their plans, and both stopped."""
        self.reserve("ann", "r_1 r_2 r_3 r_19")
        self.reserve("bob", "r_4 r_5 r_6 r_19")
        for who, names in (("ann", "r_1..r_3"), ("bob", "r_4..r_6")):
            self.share(who, names, "all done")
        self.assertIn("Yours now: r_19.", self.reserve("ann"))
        self.assertIn("Teammates are still on r_19", self.reserve("bob"))
        self.stop("ann")
        self.assertIn("Yours now: r_19.", self.reserve("bob"))

    def test_what_an_agent_gave_up_is_not_handed_back_to_it(self):
        self.reserve("ann", "a_1")
        self.share("ann", "a_1", "no rule fits", "dead-end", next="a_2")
        self.share("ann", "a_2", "legs is 2")
        text = self.reserve("ann")
        self.assertIn("Still open, and you gave it up: a_1.", text)
        self.assertNotIn("Yours", text)
        self.assertIn("Yours now: a_1.", self.reserve("bob"))
        self.reserve("bob", drop="a_1")
        self.assertIn("Yours now: a_1.", self.reserve("ann", "a_1"))  # It may change its mind.

    def test_the_last_things_get_a_second_try(self):
        self.reserve("ann", "a_1")
        text = self.reserve("bob")
        self.assertRegex(text, r"Teammates are still on a_1 \(.+\). Ask again in 2m")
        with self.later(130):
            self.assertIn("Try a_1 too", self.reserve("bob"))
        with self.later(135):
            self.assertIn("You are also trying a_1.", self.reserve("bob"))
            self.assertIn("Teammates are still on a_1", self.reserve("cat"))

    def test_when_everything_is_finished_the_agent_may_stop(self):
        self.reserve("ann", "a_1")
        text = self.share("ann", "a_1", "legs is 1")
        self.assertIn("Before you stop, call hive_claim without names", text)
        self.assertIn("Everything that your team has named is finished", self.reserve("ann"))

    def test_a_passing_fact_about_abandoned_work_is_mentioned(self):
        self.reserve("ann", "upload.py")
        self.stop("ann")
        self.share("cat", "upload.py", "times out over 8 MB", next="retry.py")
        self.assertIn("Something is proven about upload.py", self.reserve("bob"))

    def test_written_work_that_waits_for_others_does_not_block_the_next_claim(self):
        """Porting race: amber held three written files, so Hive told copper that nobody had the fourth."""
        self.reserve("ann", "a.py b.py c.py")
        self.share("ann", "a.py, b.py, c.py", "written, they wait for coord.py", "hunch", next="d.py")
        self.reserve("bob", "x.py")
        self.assertRegex(self.reserve("bob", "d.py"), r"Taken, so leave them: d.py \(")

    def test_what_a_teammate_wants_next_is_said(self):
        self.reserve("ann", "a_1 a_2 a_3 a_4")
        self.assertRegex(self.look("bob", "a_4"), r"\w+ wants to do a_4 next, but has not started")
        self.assertRegex(self.reserve("bob", "b_1"), r"Nobody has these yet: a_4 \(\w+ wants it next\)")

    def test_work_that_was_done_without_a_free_place_counts_as_finished(self):
        self.reserve("ann", "a_1 a_2 a_3 a_4")
        self.share("ann", "a_1, a_4", "legs is 1", next="a_2")
        self.assertRegex(self.reserve("bob", "a_4 b_1"), r"Already finished: a_4 \(")

    def test_only_one_agent_gets_a_name(self):
        with ThreadPoolExecutor(3) as pool:
            texts = list(pool.map(lambda who: self.reserve(who, "a_1"), ("ann", "bob", "cat")))
        self.assertEqual(sum("Yours now: a_1" in t for t in texts), 1)

    def test_squads_claim_apart(self):
        for name, title in (("ann", "[red] A"), ("bob", "[blue] B")):
            self.sql("UPDATE _t_threads SET payload_json=json_set(payload_json,'$.title',?) WHERE thread_id=?", (title, name))
        self.reserve("ann", "a_1")
        self.assertIn("Yours now: a_1", self.reserve("bob", "a_1"))

    def test_is_off_by_default(self):
        write_json(self.root / ".hive/automatic.json", {})
        self.assertIn("off", self.reserve("ann", "a_1"))
        self.share("ann", "a_2", "on when legs is 1", next="a_1")
        text = self.look("bob", next="a_1")
        self.assertNotIn("Taken", text)
        self.assertIn("in their plans", text)


for name in [n for n in dir(Base) if n.startswith("test_")]:
    setattr(Claims, name, None)  # They already run in test_share.
del Base
