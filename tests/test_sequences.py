"""fix_all_sequences must never move an id sequence BACKWARDS, not even by what another run takes while it looks.

17-Nov and 20-Nov: the GitHub backup run's resync set a sequence to MAX(id) while the PC's run held uncommitted rows with higher
ids; the next insert then died on 'duplicate key (id)=170544' and a whole pipeline step was lost. The first fix read the
sequence's position in one statement and wrote it back in the next, so it still rewound past the ids the other run took in
between: 'duplicate key' again on 08, 10 and 16-Dec. This fake database therefore lets 'the other run' take 10 ids after EVERY
statement, which is what production does."""
import re

import pytest

import db


class _Db:
    url = "postgresql://x"

    def __init__(self, last, max_id, is_called=True):
        self.last, self.max_id, self.is_called, self.rewound = last, max_id, is_called, False

    def connect(self): return self
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def commit(self): pass

    def _set(self, value):
        self.rewound = self.rewound or value < self.last
        self.last, self.is_called = value, True

    def execute(self, stmt, *a, **k):
        sql, value = str(stmt), None
        if sql.startswith("SELECT pg_get_serial_sequence"):
            value = "public.t_id_seq"
        elif "setval" in sql:
            greatest = re.search(r"GREATEST\(.*?, (\d+), 1\)", sql)
            if greatest:                                                       # the old two-statement form
                self._set(max(self.max_id, int(greatest.group(1)), 1))
            else:
                assert "WHERE m.mx > s.last_value OR (m.mx = s.last_value AND NOT s.is_called)" in sql, sql
                if self.max_id > self.last or (self.max_id == self.last and not self.is_called):
                    self._set(self.max_id)
        elif "last_value" in sql:
            value = self.last
        if self.other_run:
            self.last += 10

        class R:
            def scalar(s): return value
        return R()

    other_run = False


def test_ids_another_run_takes_meanwhile_are_never_handed_out_again(monkeypatch):
    d = _Db(last=500, max_id=480); d.other_run = True
    monkeypatch.setattr(db, "get_engine", lambda: d)
    db.fix_all_sequences()
    assert not d.rewound


@pytest.mark.parametrize("last,max_id,is_called,after,why", [
    (500, 480, True, 500, "a sequence ahead of the table is left alone"),
    (100, 480, True, 480, "a sequence behind the table (a restore, ids inserted by hand) is moved up to it"),
    (1, 1, False, 1, "a never-used sequence beside a row with id 1 is marked used, or the next insert collides with it"),
])
def test_a_sequence_is_only_ever_moved_forward(monkeypatch, last, max_id, is_called, after, why):
    d = _Db(last, max_id, is_called)
    monkeypatch.setattr(db, "get_engine", lambda: d)
    db.fix_all_sequences()
    assert d.last == after and d.is_called and not d.rewound, why
