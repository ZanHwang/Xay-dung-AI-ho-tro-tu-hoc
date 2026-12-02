"""Forgetting model for reviews (G 5.2, 02/12/2026): FSRS-6 (Free Spaced
Repetition Scheduler, open-spaced-repetition / the `fsrs` package, the
scheduler Anki uses) with its default parameters.

Each question the learner answered is a card; its answers, oldest first, are
replayed through FSRS (right -> Good, wrong -> Again) with their real times,
which gives the card's stability S (days until recall falls to 90%) and
difficulty. The question is due again when the chance to still recall it
falls to TARGET_RECALL; with TARGET_RECALL = 0.9 that is S days after the
last answer. Minute learning steps and fuzzing are off: an app quiz has no
"again in 1 minute" and the dates stay the same for the same answers.

(Before: half-life regression trained on Duolingo data - research/forgetting.
It gave every question a wait of a few days, even one just answered wrong,
so the app does not use it.)"""
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

from fsrs import Card, Rating, Scheduler

TARGET_RECALL = 0.9
MIN_INTERVAL, MAX_INTERVAL = timedelta(hours=1), timedelta(days=60)

SCHEDULER = Scheduler(
    desired_retention=TARGET_RECALL,
    learning_steps=(),
    relearning_steps=(),
    maximum_interval=MAX_INTERVAL.days,
    enable_fuzzing=False,
)

Answers = Iterable[tuple[datetime, bool]]


def _utc(moment: datetime) -> datetime:
    """The app stores UTC times without a time zone (datetime.utcnow)."""
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


def card_after(answers: Answers) -> Optional[Card]:
    """The FSRS card after the given (time, right?) answers; None without any."""
    card = None
    for moment, correct in sorted(answers, key=lambda item: item[0]):
        card, _ = SCHEDULER.review_card(card or Card(card_id=1), Rating.Good if correct else Rating.Again,
                                        review_datetime=_utc(moment))
    return card


def _curve() -> tuple[float, float]:
    """FSRS-6 forgetting curve R(t) = (1 + FACTOR * t / S) ** DECAY."""
    decay = -SCHEDULER.parameters[20]
    return decay, 0.9 ** (1 / decay) - 1


def _days_until(card: Card, target: float) -> float:
    """Days after the last answer until recall falls to `target`."""
    decay, factor = _curve()
    return card.stability / factor * (target ** (1 / decay) - 1)


def review_interval(answers: Answers) -> timedelta:
    """Time from the last answer until recall falls to TARGET_RECALL."""
    card = card_after(answers)
    if card is None:
        return MIN_INTERVAL
    return min(max(timedelta(days=_days_until(card, TARGET_RECALL)), MIN_INTERVAL), MAX_INTERVAL)


def recall(answers: Answers, now: Optional[datetime] = None) -> float:
    """Chance the learner still recalls the question at `now` (UTC). Computed
    here with the time in fractions of a day (the package counts whole days,
    so anything answered today would be 100%)."""
    card = card_after(answers)
    if card is None:
        return 0.0
    moment = _utc(now) if now else datetime.now(timezone.utc)
    days = max((moment - card.last_review).total_seconds(), 0.0) / 86400
    decay, factor = _curve()
    return float((1 + factor * days / card.stability) ** decay)
