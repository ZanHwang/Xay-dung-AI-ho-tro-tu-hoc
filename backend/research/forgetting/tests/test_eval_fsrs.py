"""G 5.3: FSRS replayed over Duolingo-like traces."""
import numpy as np
import pandas as pd

from forgetting import eval_fsrs


def traces(n_words=300, sessions=6, seed=3):
    rng = np.random.default_rng(seed)
    rows = []
    for w in range(n_words):
        ts, seen, right = 1_000_000 + int(rng.integers(0, 86400)), int(rng.integers(1, 5)), 0
        right = int(rng.integers(0, seen + 1))
        for _ in range(sessions):
            delta = int(rng.uniform(0.02, 20) * 86400)
            ts += delta
            s_seen = 2
            s_right = int(rng.integers(0, 3))
            rows.append({"p_recall": s_right / s_seen, "timestamp": ts, "delta": delta, "user_id": f"u{w % 7}",
                         "lexeme_id": f"w{w}", "history_seen": seen, "history_correct": right,
                         "session_seen": s_seen, "session_correct": s_right})
            seen, right = seen + s_seen, right + s_right
    df = pd.DataFrame(rows)
    df["delta_days"] = df["delta"] / 86400
    return df


def test_recall_curve():
    assert abs(eval_fsrs.recall(3.0, 3.0) - 0.9) < 1e-9  # stability = days to 90%
    assert eval_fsrs.recall(3.0, 0) == 1.0
    assert eval_fsrs.recall(3.0, 30) < eval_fsrs.recall(3.0, 10)


def test_replay_marks_first_sessions_and_tracks_memory():
    df = traces()
    p, seen_before = eval_fsrs.predict_fsrs(df)
    first = ~df.duplicated(["user_id", "lexeme_id"]).to_numpy()
    assert (seen_before == ~first).all()
    assert ((p > 0) & (p < 1)).all()
    # recall that FSRS-6 itself generates (plus noise) is predicted better than by a constant
    rng = np.random.default_rng(4)
    y = np.clip(p + rng.normal(0, 0.05, len(p)), 0, 1)
    assert np.mean(np.abs(y - p)) < np.mean(np.abs(y - y.mean())) / 2
    # longer gaps -> lower predicted recall, other things equal
    later = df.copy()
    later["delta"] = later["delta"] * 3
    assert eval_fsrs.predict_fsrs(later)[0][first].mean() < p[first].mean()


def test_main_writes_the_report(tmp_path, monkeypatch, capsys):
    df = traces(120)
    df.drop(columns=["delta_days"]).to_csv(tmp_path / "t.csv.gz", index=False)
    monkeypatch.setattr(eval_fsrs, "RESULTS", tmp_path / "fsrs")
    monkeypatch.setattr("sys.argv", ["x", "--data", str(tmp_path / "t.csv.gz"), "--nrows", "10000"])
    eval_fsrs.main()
    report = (tmp_path / "fsrs" / "ket-qua.md").read_text(encoding="utf-8")
    assert "FSRS-6" in report and "Lịch bậc thang cũ" in report and "HLR" not in report
    assert (tmp_path / "fsrs" / "hieu-chinh.png").is_file()
