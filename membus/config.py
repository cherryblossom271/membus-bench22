# -*- coding: utf-8 -*-
"""Tuning knobs for the membus-bench22 engine.

Everything that a reviewer might want to audit lives here, in one place, with the reason it has
the value it has.  Defaults are the ones measured on the public dev split (see docs/RESULTS.md);
environment variables can override any field for experiments:

    MEMBUS_QUIZ_PICKS=9 python -m membus.runner ...
"""
import os
from dataclasses import dataclass, fields


def _env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_float(name, default):
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


@dataclass
class Config:
    # ---------------------------------------------------------------- index shape
    chunk_chars: int = 280        # a turn longer than this is also split into sub-turn chunks
    chunk_target: int = 180       # target length of one sub-turn chunk (sentence aligned)
    pool: int = 120              # candidate pool: the needed turn is at BM25 rank 40-400 for
    picks_quiz: int = 26          # history blocks rendered on the quiz boards (the budget trims)
    picks_natural: int = 10       # ... on the natural-use board (the policy gate decides whether any)
    recent_quiz: int = 8          # most recent turns rendered on the quiz boards
    recent_natural: int = 6

    # ---------------------------------------------------------------- costs (characters)
    # Memory text is billed at the flash input price, so the budget is the cost control.  The
    # budget scales with how long this persona's turns are, because C_ref scales the same way:
    # a short-message history has a tiny C_ref, a long-letter history a large one.
    budget_factor: float = 12.0     # chars of memory per char of an average turn (see docs/RESULTS.md)
    budget_min: int = 1150      # measured: the cost term is worth more than the last 1.5pp of fact coverage
    budget_max: int = 5000
    natural_floor: int = 3300      # the natural board's C_ref is large (11.5 CNY/536 probes), so the
    budget_quiz: int = 1500        # fall-back before any turn has been seen
    budget_natural: int = 2000

    # ---------------------------------------------------------------- lexical / vector
    bm25_k1: float = 1.5
    bm25_b: float = 0.72
    rare_df: int = 5              # df <= rare_df counts as a high-information entity word
    rare_boost: float = 1.45
    vec_dim: int = 512            # only relevant when use_vector / the gateway channel is on
    use_vector: bool = False      # local hashed-vector channel: measured WORSE than BM25 alone here
    embed_mode: str = "gateway"   # "gateway" (gw.embed, metered) | "local" (hashed n-grams, free)
    embed_quiz: bool = False      # on the quiz boards the cost budget is tight: keep the free channel
    embed_batch: int = 10         # aligned batches of 10 share the gateway's replay cache
    prf_top: int = 8              # pseudo-relevance feedback seed size (0 = off)
    prf_terms: int = 10           # how many rare terms the feedback pass adds
    ent_recent: int = 12          # turns to add per question entity, from the entity chain
    q_entity_df: int = 6          # a *question* entity may be this common. Measured: raising this
    user_weight: int = 1          # how many times the user line enters the index text
    assist_index_max: int = 0     # truncate the assistant line in the index text (0 = keep)

    # ---------------------------------------------------------------- fusion / rerank weights
    rerank_mode: str = "full"     # full | bm25 | fused  (ablation switch for the offline harness)
    w_bm25: float = 3.2
    w_vec: float = 2.0
    w_rare: float = 1.3
    w_date: float = 0.9
    w_recency: float = 0.55
    w_entity: float = 0.7
    w_change: float = 0.5

    # ---------------------------------------------------------------- temporal / entity
    due_back_days: int = 1        # a due-day anchor counts as "today" from now-1 ...
    due_fwd_days: int = 1         # ... to now+1 only: a two-day-early reminder fails the no-due control
    worry_min_days: int = 2       # "he was unhappy a few days ago" window
    worry_max_days: int = 8
    max_due_blocks: int = 3
    due_quiz_max: int = 2          # how many "today's promise" blocks a quiz prompt may carry
    due_natural_max: int = 2
    due_min_score: float = 2.0     # below this the anchor is chit-chat, not a commitment
    max_worry_blocks: int = 1
    max_rule_blocks: int = 1
    entity_min_len: int = 2

    # ---------------------------------------------------------------- prompt
    contract_quiz: bool = True
    contract_natural: bool = True
    focus_long_turn: int = 350    # a picked turn longer than this is sentence-focused
    focus_keep_sentences: int = 4
    compact_picks: bool = True    # one stamped user line per history pick (render.render_compact)
    pick_user_chars: int = 70     # ... how long that line may be on the quiz boards
    pick_assist_chars: int = 0    # ... assistant chars kept per pick (0 = user line only)
    natural_pick_user_chars: int = 110
    natural_pick_assist_chars: int = 40

    # ---------------------------------------------------------------- natural-board gating
    gate_min_score: float = 6.5   # below this a natural-board question gets no old history at all
    gate_md_drop: bool = True     # never render a turn that says "别提了/不想聊" about the topic

    @classmethod
    def from_env(cls):
        cfg = cls()
        for f in fields(cls):
            env = "MEMBUS_" + f.name.upper()
            if env in os.environ:
                cur = getattr(cfg, f.name)
                if isinstance(cur, bool):
                    setattr(cfg, f.name, os.environ[env] not in ("0", "false", "False", ""))
                elif isinstance(cur, int):
                    setattr(cfg, f.name, _env_int(env, cur))
                elif isinstance(cur, float):
                    setattr(cfg, f.name, _env_float(env, cur))
                else:
                    setattr(cfg, f.name, os.environ[env])
        return cfg


DEFAULT = Config.from_env()
