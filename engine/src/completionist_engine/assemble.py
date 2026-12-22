"""Puts the engine together from the config and whatever data files exist."""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from completionist_engine.brain import LocalBrain
from completionist_engine.config import Config
from completionist_engine.counts import NO_COUNTS, Counts
from completionist_engine.engine import Engine
from completionist_engine.fuzzy import FuzzyIndex
from completionist_engine.metrics import Metrics
from completionist_engine.ngrams import NgramTable
from completionist_engine.personal import PersonalStore
from completionist_engine.phrases import PhraseService
from completionist_engine.tense import load_tense_forms
from completionist_engine.vocabulary import filter_vocabulary
from completionist_engine.words import WordCompleter

logger = logging.getLogger("completionist_engine")

NGRAMS_FILE = "ngrams.sqlite"
PERSONAL_FILE = "personal.sqlite"
METRICS_FILE = "metrics.sqlite"


@dataclass
class Assembled:
    engine: Engine
    personal: PersonalStore | None
    ngrams: NgramTable | None
    phrases: PhraseService | None = None
    metrics: Metrics | None = None
    brain: LocalBrain | None = None

    def flush(self) -> None:
        """Save what's been learned and counted (called every few seconds and on exit)."""
        if self.personal is not None:
            self.personal.flush()
        if self.metrics is not None:
            self.metrics.flush()

    async def aclose(self) -> None:
        """Release network resources (call before `close`)."""
        if self.phrases is not None:
            await self.phrases.aclose()

    def close(self) -> None:
        if self.personal is not None:
            self.personal.close()
        if self.metrics is not None:
            self.metrics.close()
        if self.ngrams is not None:
            self.ngrams.close()
        if self.brain is not None:
            self.brain.close()


def assemble_engine(
    config: Config,
    vocabulary: list[tuple[str, float]],
    *,
    core_rank: int = 20_000,
) -> Assembled:
    """The engine with n-gram ranking (if `ngrams.sqlite` is in the data folder), personal learning and phrases.

    Phrases need an API key: `api_key` under `[phrase]` in the config.
    """
    ngrams = _open_ngrams(config)
    if ngrams is not None:
        vocabulary = filter_vocabulary(vocabulary, ngrams.unigram_stats(), core_rank=core_rank)
    learning_enabled = config.learning or any(profile.learning is True for profile in config.app_profiles)
    personal = PersonalStore(config.data_dir / PERSONAL_FILE) if learning_enabled else None
    fuzzy = FuzzyIndex({word.lower() for word, _ in vocabulary})
    ranking = _WhileLearning(personal, lambda: engine.config.learning) if personal is not None else None
    completer = WordCompleter(vocabulary, ngrams=ngrams, personal=ranking, promote_after=config.promote_after, fuzzy=fuzzy,
                             tense_forms=load_tense_forms())
    metrics = Metrics(config.data_dir / METRICS_FILE)
    phrases = _phrase_service(config, metrics)
    brain = _local_brain(config)
    engine = Engine(completer, config, personal=personal, phrases=phrases, metrics=metrics, brain=brain)
    return Assembled(engine, personal, ngrams, phrases, metrics, brain)


class _WhileLearning:
    """The personal store as the ranker sees it: it counts for nothing while learning is off in the config."""

    def __init__(self, store: PersonalStore, enabled: Callable[[], bool]) -> None:
        self._store = store
        self._enabled = enabled

    def counts(self, context: tuple[str, ...], prefix: str) -> Counts:
        return self._store.counts(context, prefix) if self._enabled() else NO_COUNTS


def _open_ngrams(config: Config) -> NgramTable | None:
    path = config.data_dir / NGRAMS_FILE
    if not path.exists():
        logger.info("no n-gram file at %s: ranking by word frequency only (completionist-build-ngrams makes one)", path)
        return None
    try:
        table = NgramTable(path)
    except (ValueError, OSError) as err:
        logger.warning("ignoring n-gram file %s: %s", path, err)
        return None
    logger.info("using n-gram file %s", path)
    return table


def _phrase_service(config: Config, metrics: Metrics) -> PhraseService | None:
    phrase = config.phrase
    service = PhraseService(phrase, metrics=metrics)
    if service.available:
        logger.info("phrases on: %s at %s", ", ".join(phrase.provider.models), phrase.provider.base_url)
    else:
        logger.info("phrases off: add your key as api_key under [phrase] in the config file to turn them on")
    return service


def _local_brain(config: Config) -> LocalBrain | None:
    if not config.brain.enabled:
        return None
    brain = LocalBrain(
        config.data_dir,
        models_dir=config.brain.models_dir,
        active_model=config.brain.model,
        tau=config.brain.tau,
        max_phrase_words=config.brain.max_phrase_words,
        threads=config.brain.threads,
    )
    if brain.available:
        logger.info("local brain on: %s (tau=%.2f)", brain.active_slug, config.brain.tau)
    else:
        logger.info("local brain standby: no packaged GGUF models found under %s", config.data_dir / "models")
    return brain
