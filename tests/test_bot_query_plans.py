"""Every SQL statement the bot runs, and the import's session lookup, must use an index.

A full scan of messages/sessions costs every row on a metered free plan (Turso 500M reads/month,
D1 5M/day). On 2026-11-17 one unindexed lookup in the import read ~750M rows and used up both.
This test builds the schema from bot/migrations in a temporary SQLite file and checks the plans.
"""
import glob, os, re, sqlite3, tempfile, unittest

BOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bot")
BIG = ("messages", "sessions", "session_vectors", "chunks")
# Statements allowed to read a whole persona on purpose (exact vector search; nightly facts).
ALLOWED = ("vector_distance_cos",)


def bot_sql():
    src = "".join(open(p, encoding="utf-8").read() for p in glob.glob(os.path.join(BOT, "src", "*.ts")))
    out = set()
    pat = r'(?:prepare\(\s*|\?\s*|:\s*)(`[^`]+`|"(?:SELECT|UPDATE|DELETE)[^"]+")'
    for m in re.finditer(pat, src):
        s = re.sub(r"\$\{[^}]+\}", "?", m.group(1)[1:-1])
        if s.strip().upper().startswith(("SELECT", "UPDATE", "DELETE")) and not any(a in s for a in ALLOWED):
            out.add(s)
    return sorted(out)


class TestQueryPlans(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.con = sqlite3.connect(os.path.join(cls.tmp, "plan.db"))
        for f in sorted(glob.glob(os.path.join(BOT, "migrations", "*.sql"))):
            cls.con.executescript(open(f, encoding="utf-8").read())

    def plan(self, sql):
        return " | ".join(r[3] for r in self.con.execute("EXPLAIN QUERY PLAN " + sql.replace("?", "1")))

    # Partial indexes hold only a small backlog/live subset; scanning them is the point.
    PARTIAL = ("ix_chunks_backlog", "ix_sessions_backlog", "ix_messages_live")

    def assert_no_big_scan(self, sql):
        p = self.plan(sql)
        for t in BIG:
            for m in re.finditer(r"\bSCAN {}\b( USING (?:COVERING )?INDEX (\w+))?".format(t), p):
                if m.group(2) in self.PARTIAL:
                    continue
                self.fail("full scan of {} in: {}\n  plan: {}".format(t, " ".join(sql.split())[:160], p))

    def test_full_text_search_reads_the_index_first(self):
        for sql in bot_sql():
            if "messages_fts" in sql and "MATCH" in sql:
                with self.subTest(sql=" ".join(sql.split())[:80]):
                    first = self.plan(sql).split(" | ")[0]
                    self.assertIn("messages_fts", first, "the full-text index must drive the query: " + self.plan(sql))

    def test_import_session_lookup_is_indexed(self):
        self.assertIn("ix_sessions_persona_summary", self.plan("SELECT id FROM sessions WHERE persona = ? AND summary = ?"))

    def test_every_bot_query_uses_an_index(self):
        sqls = bot_sql()
        self.assertGreater(len(sqls), 20)
        for s in sqls:
            with self.subTest(sql=" ".join(s.split())[:80]):
                self.assert_no_big_scan(s)


if __name__ == "__main__":
    unittest.main()
