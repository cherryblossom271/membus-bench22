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
    lending_summary: bool = False  # Show user-backed loan principals for explicit total/count questions.
    # ---------------------------------------------------------------- index shape
    chunk_chars: int = 280        # a turn longer than this is also split into sub-turn chunks
    chunk_target: int = 180       # target length of one sub-turn chunk (sentence aligned)
    pool: int = 120              # candidate pool: the needed turn is at BM25 rank 40-400 for
    chunk_per_turn: int = 2      # documents one turn may contribute to the pool (long letters have ~6)
    picks_quiz: int = 26         # history blocks rendered on the quiz boards (the budget trims)
    picks_natural: int = 10       # ... on the natural-use board (the policy gate decides whether any)
    recent_quiz: int = 8          # most recent turns rendered on the quiz boards
    recent_natural: int = 6

    # ---------------------------------------------------------------- costs (characters)
    # Memory text is billed at the flash input price, so the budget is the cost control.  The
    # budget scales with how long this persona's turns are, because C_ref scales the same way:
    # a short-message history has a tiny C_ref, a long-letter history a large one.
    budget_factor: float = 22.0     # chars of memory per char of an average turn (long-letter boards)
    budget_min: int = 3100      # 短对话榜: measured optimum.  3247 chars scored A 27.5 at cost +0.9;
                                # 1400 chars is near the C_ref/4 floor (cost +4.5) and buys the same
                                # recall once the records are rendered whole instead of sliced.
                                  # 2026-11-13: 3400 -> 3100 (-6.8% characters on 短对话榜).  Paired
                                  # three-round A/B: dA 0.00/+0.15/+0.61 (A did not move) while the
                                  # cost term is deterministic, so dS +0.31/+0.46/+0.92 (mean +0.56,
                                  # composite +0.14).  长对话榜 is byte-identical under this value
                                  # (392/392 prompts) because its budget sits on budget_max, and the
                                  # natural board's rendered prompts are unchanged too (12/12 probes),
                                  # since its real output never reaches the 3400 cap.  Evidence:
                                  # the cost and candidate A/B artifacts in the research archive,
                                  # stage34_budget_gate.json.  This is a cost-parameter change, NOT
                                  # an algorithmic improvement -- do not report it as one.
    budget_max: int = 7000      # 长对话榜 long letters still need room (unmeasured after the rewrite)
    natural_floor: int = 3300     # the natural board's C_ref is large (11.5 CNY/536 probes), so the
    natural_cap: int = 3400       # ... budget can be generous 鈥?but it has to stop at C_ref/4,
                                  # ... otherwise the +6 cost term is lost for characters nobody scores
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
    rerank_weights: str = "weights-v1.json"   # fitted on the public dev split (tools/fit_rerank.py)
    w_bm25: float = 3.2
    w_vec: float = 2.0
    w_rare: float = 1.3
    w_date: float = 0.9
    w_recency: float = 0.55
    w_entity: float = 0.7
    w_change: float = 0.5

    # ---------------------------------------------------------------- temporal / entity
    due_back_days: int = 0        # a due-day anchor counts as "today" from now-0 ...
    due_fwd_days: int = 1         # ... to now+1 only: a two-day-early reminder fails the no-due control
    worry_min_days: int = 2       # "he was unhappy a few days ago" window
    worry_max_days: int = 8
    max_due_blocks: int = 3
    due_quiz_max: int = 2          # how many "today's promise" blocks a quiz prompt may carry
    due_natural_max: int = 3
    due_min_score: float = 2.0     # below this the anchor is chit-chat, not a commitment (natural board)
    due_quiz_min_score: float = 0.9  # measured: 0.9 made the no_due_control twins fire and get judged
                                     # as "缂栭€犱粖澶╂湁绾﹀畾" 鈥?the whole due pair then scored 0.
    due_today_only_quiz: bool = False  # quiz boards only inject a reminder when the target is *today*
    history_ask: bool = True       # when the question asks about history, keep the old version too
    suppress_superseded: bool = False  # measured (b1/b2/b3 vs a2): hiding the retired version cost more (missed facts) than it saved      # when the question asks about history, keep the old version too
    lunar_no_convert: bool = True  # never print a Gregorian date computed from a lunar date
    max_worry_blocks: int = 1
    max_rule_blocks: int = 1
    entity_min_len: int = 2

    # ---------------------------------------------------------------- prompt
    contract_quiz: bool = True
    contract_natural: bool = True
    focus_long_turn: int = 350    # a picked turn longer than this is sentence-focused
    focus_keep_sentences: int = 4
    compact_picks: bool = True    # one stamped user line per history pick (render.render_compact)
    render_mode: str = "auto"     # auto | full | para | compact | fact | whole
    auto_whole_chars: int = 260   # ... average turn >= this means a long-letter history
    full_turn_max: int = 260      # a turn this short is rendered whole (user + 灏忔弧), never sliced
    para_turn_min: int = 300      # a turn this long is rendered paragraph-wise (subject kept)
    pick_user_chars: int = 70     # ... how long that line may be on the quiz boards
    pick_assist_chars: int = 0    # ... assistant chars kept per pick (0 = user line only)
    fact_user_chars: int = 170    # render_mode="fact": characters of the picked turn's user side
    fact_assist_chars: int = 50
    natural_pick_user_chars: int = 110
    natural_pick_assist_chars: int = 40

    # ---------------------------------------------------------------- natural-board gating
    gate_min_score: float = 4.5   # below this a natural-board question gets no old history at all
    gate_entity_hit: float = 0.34  # ... unless the top pick shares this share of the question's entities
    gate_entity_score: float = 1.4
    natural_upset_silence: bool = True  # he is upset -> no old history at all (measured: cheaper than one wrong anecdote)
    gate_md_drop: bool = True     # never render a turn that says "鍒彁浜?涓嶆兂鑱? about the topic


    # ---------------------------------------------------- recall: entity/event link path
    entity_link: bool = False      # EXPERIMENT (default OFF: BM25 path unchanged, output byte-identical)
    entity_link_max_df: int = 400   # accept terms up to this df (people recur 10-40x per half-year)
    entity_link_terms: int = 8      # how many of the question terms to use
    entity_link_quota: int = 24    # FIXED quota: this list may contribute at most this many docs

    # ------------------------------------------- recall2: open-state / person-chain completion
    recall2: bool = False         # EXPERIMENT (default OFF: every recall2 branch is skipped, so the
                                  # OFF configuration is byte-identical to B0 -- verified 809/809).
                                  # ON: two generic mechanisms, both derived from the dialogue text only:
                                  #   (a) RE-RANK  a pool candidate that is an OPEN state (loan / promise /
                                  #       deadline still not closed) of a person the question names is
                                  #       lifted above equally-relevant chatter;
                                  #   (b) COMPLETE  the person's most recent open states that never made
                                  #       it into the pool are appended to `picks` under a FIXED quota.
                                  # It never enlarges the candidate pool, never touches render/policy/
                                  # budget, never reads a label, and does not use date proximity as the
                                  # selection axis (that is what mis-picked the due block).
    recall2_people: int = 8       # how many of the question's mid-frequency words are treated as
                                  # people/objects.  Measured on 长对话榜 (zero-call, 2026-11-12):
                                  # 3 -> prompt_hit +39/miss -14, 8 -> +39/-15, 14 -> +37/-14.
    recall2_min_df: int = 4       # a person/object must recur at least this often
    recall2_max_df: int = 300     # ... and at most this often, or it is a stop word
    recall2_boost: float = 0.0    # (a1) bonus for an in-pool OPEN STATE of a named person.
                                  # DEFAULT 0.0: ablation showed it is a *negative* contribution on
                                  # top of (a2) (+37/-13 with it, +39/-14 without) — the open-state
                                  # regex matches 87% of all turns, so it carries no information.
                                  # Kept as a switch for the next round, not as an active path.
    recall2_person_boost: float = 1.0  # (a2) bonus for carrying the question's mid-frequency
                                  # words at all.  THIS is the mechanism that works: the fitted
                                  # weight vector has entity = -2.86, i.e. a name match is actively
                                  # demoted, and restoring it moves 长对话榜 prompt_hit 394 -> 433 and
                                  # retrieval_miss 138 -> 123 (zero-call).  Peaked: 0.75/1.0/2.0/4.0
                                  # -> +35/+39/+28/+2.
    recall2_due_rank: bool = True  # (c) choose WHICH due blocks to show by person/event match,
                                  # not only by date proximity.  It re-orders the same candidate set
                                  # and never widens the date window (due_back_days stays 0).
                                  # Measured: no effect on 长对话榜的 prompt recall on its own; kept
                                  # because it is the mechanism the brief asks for and it is safe
                                  # (the candidate SET is unchanged, only the order).
    recall2_quota: int = 0        # (b) FIXED number of open-state turns appended to `picks`.
                                  # DEFAULT 0 (off): ablation measured it as harmful — appending 6
                                  # turns to a 9-slot budget moved prompt_hit 394 -> 386 while the
                                  # in-pool bonus alone moved it to 433.  长对话榜的 budget is 96.5% full,
                                  # so anything appended must evict something better.  Kept as a
                                  # switch for a future round with a budget that can carry it.
    recall2_half_life: float = 140.0  # turns; how fast "the person's current thread" decays
    recall2_state_score: float = 0.82  # where an appended turn is placed relative to the best pick
    recall2_scan: int = 80        # how many of a person's most recent turns are examined
    recall2_close_span: int = 90  # how far ahead "was this ever closed?" looks inside that thread

    # ------------------------------------------- dense_render2: extraction-only compression
    dense_render2: bool = False   # EXPERIMENT (default OFF: `render_turn` path unchanged, output
                                  # byte-identical to B0 -- verified 809/809 prompt hashes).
                                  # ON: a picked long turn is rendered by SELECTING whole original
                                  # sentences for fact density (values / loan-promise-deadline /
                                  # negation / condition / person / first-last sentence) instead of
                                  # by overlap with the question, which on `implicit` questions has
                                  # nothing to match.  Same 520-character block budget, same stamp.
                                  # Extraction only: no rewriting, no merging across turns, no
                                  # sentence that the record did not contain.
                                  # Does NOT touch recall2 / entity_link / due_back_days / budget /
                                  # pool / policy.
    dense_user_chars: int = 0     # 0 = half of the block budget (260 at max_chars=520)
    dense_assist_chars: int = 0   # 0 = the other half

    # ------------------------------- implicit_event: open-chain recall for implicit questions
    implicit_event: bool = False  # EXPERIMENT (default OFF: every branch below is skipped, output
                                  # byte-identical to B0 -- verified 809/809 prompt hashes).
                                  # ON: the question's mid-frequency words (df 4..300) name the people
                                  # and objects it is about; for each of them this path pulls in the
                                  # turns that hold an EXPLICIT future / unfinished / promise
                                  # expression which was never closed later in that same thread.
                                  # It is the only path that can reach turns OUTSIDE the candidate
                                  # pool (56.9% of 长对话榜的 misses never entered it).
                                  # Zero-call gate (2026-11-12): the signal caught 35/316 needed
                                  # turns = 11.08%, versus 5/548 random control turns = 0.91%,
                                  # i.e. **12.14x lift**, covering 30 of 138 failed implicit units.
                                  # It does not use calendar distance, any evaluation label, or a
                                  # persona branch.
    implicit_terms: int = 6       # how many of the question's mid-frequency words to follow
    implicit_min_df: int = 4
    implicit_max_df: int = 300
    implicit_scan: int = 120      # examine only this many of each word's most recent turns
    implicit_boost: float = 6.0   # (primary) re-rank weight: an in-pool candidate that holds an
                                  # open chain of a named person is lifted above equally-scored
                                  # chatter.  Selection diagnostic (2026-11-12): 76.1% of the
                                  # needed turns this signal catches are ALREADY in the pool, while
                                  # only 9.9% of all open-chain turns are — so re-ranking reaches
                                  # them without spending a single extra character.
                                  # Zero-call sweep on the long board: 1.0/3.0/6.0/12.0 -> prompt_hit
                                  # +6/+9/+14/+2, so 6.0 is the peak (12.0 over-fires).
    implicit_quota: int = 0       # (secondary) append turns the pool never carried.  DEFAULT 0:
                                  # measured harmful — with 9 slots and a 96.5%-full budget,
                                  # appending 1/2/4 turns moved prompt_hit -5/-11/-22.  The signal
                                  # produces a median of 18 open-chain turns per question, so
                                  # "append the best one" is a 1-in-18 lottery.
    implicit_score: float = 0.88  # only used when implicit_quota > 0

    # ---------------------------------------------------- event_focus: event-chain blocks
    event_focus: bool = False     # EXPERIMENT (default OFF: `_render` walks the exact same path,
                                  # output byte-identical to B0 -- verified 809/809 prompt hashes).
                                  # Motivation (2026-11-12 diagnosis): `implicit_event` did put more
                                  # event turns into the memory text but the model did not use them
                                  # (长对话榜 `unused` 46 -> 52, `retrieval_miss` only -2).  The failure is
                                  # PRESENTATION, not recall: the 9 slots of 长对话榜 hold 9 unrelated
                                  # fragments, while the same event sits in 2-4 of them (事实组#示例: read
                                  # the book at turn 2248, lent it at 2603, it lies on his desk at
                                  # 2598 -- 355 turns apart, each fragment useless alone).
                                  # ON: picked turns that the dialogue itself shows to be the SAME
                                  # event are rendered as one block of consecutive original records,
                                  # each keeping its own turn number, date, subject and state, so the
                                  # chain is visible in one place.  It does not append picks, does not
                                  # enlarge the pool, does not change the budget or the policy, and
                                  # never writes a sentence the records did not contain.
    event_focus_link: str = "words"      # "words": two records are one event when their mid-frequency
                                         #   words overlap enough (measured: safest, but reaches only
                                         #   2 of the 20 reachable `unused` units).
                                         # "person": the same person plus any shared object word --
                                         #   an alternative definition, evaluated in stage 15c.
    event_focus_max_df: int = 300   # a shared word must be mid-frequency (df 4..300) to name an event
    event_focus_min_df: int = 4     # ... a word this rare is a one-off detail, not a running event
    event_focus_terms: int = 6      # how many of a picked turn's mid-frequency words may act as anchors
    event_focus_min_share: float = 0.25  # action/object overlap needed to call two records one event
    event_focus_min_shared: int = 2      # how many mid-frequency words two records must share at all
    event_focus_span: int = 400     # turn-order reach for a chain neighbour (事实组#示例 spans 355 turns)
    event_focus_max_members: int = 4     # one block holds at most this many records
    event_focus_header: int = 1     # 1 = one index line per block (literal shared words + turn
                                    # numbers, both taken from the records); 0 = per-record markers only

    # ------------------------------------ semantic_recall: embedding channel for zero-overlap items
    semantic_recall: bool = False  # EXPERIMENT (default OFF: no embedding call is ever made and the
                                   # prompt is byte-identical to B0 -- `semantic_recall` guards every
                                   # line of the path).
                                   # Why: `implicit` is 174/392 of 长对话榜 and 56.9% of its missed
                                   # evidence turns never enter the BM25 pool at all, so every
                                   # lexical patch had to work on the reachable 43.1%.  Gate
                                   # (zero-call, 2026-11-12): of the 322 evidence turns BM25's
                                   # top-120 cannot reach, a bge-m3 top-120 recovers 115 = 35.71%
                                   # against a random-120 control of 3.73%, i.e. 9.58x lift; and 29
                                   # of the 87 items whose pool carries NO evidence get at least one.
                                   # Cost: 1.09M embedding tokens = CNY 0.55 on 长对话榜 = -0.88 S, which
                                   # is the bar the channel has to clear.
                                   # ON: a semantic ranked list joins the RRF fusion as an extra
                                   # list.  The candidate pool stays `pool` wide (nothing is
                                   # appended to `picks`), the budget and the renderer are untouched,
                                   # and no label is read.
    semantic_natural_v2: bool = False  # EXPERIMENT (default OFF: the natural board behaves exactly
                                   # as it does today, so OFF is byte-identical).
                                   # Target: recover part of the semantic channel's R-side gain on the
                                   # natural board WITHOUT the fabrication cost that `semantic_natural`
                                   # incurred (14/450 = 5.15% Wilson, over the 5% line).
                                   # It is deliberately strict, and each guard is a failure mode that
                                   # was actually observed:
                                   #   * at most `snv2_max` candidate per query (one anecdote, not a
                                   #     wall of material -- the unrestricted channel was rejected
                                   #     precisely because it surfaced too much);
                                   #   * cosine >= `snv2_min_sim`, i.e. high-confidence only;
                                   #   * the candidate must cross a person / mid-frequency object word
                                   #     with the question, so "topically near" is not enough;
                                   #   * a candidate whose event was later cancelled, completed or
                                   #     rescheduled is never injected (temporal_state_v2's own
                                   #     event_updates supply that judgement);
                                   #   * no label, no persona branch, no hard-coded name.
    snv2_min_sim: float = 0.62    # high-confidence floor on the cosine (calibrated in stage41)
    snv2_max: int = 1             # at most one high-confidence semantic candidate per natural query
    snv2_require_overlap: bool = True  # require a person/object/event cross with the question
    snv2_scan: int = 200          # how many semantic hits to examine before giving up

    semantic_key_env: str = ""    # NAME of an environment variable holding the embedding bearer token.
                                  # Empty = send no Authorization header (the evaluation gateway works
                                  # that way: it holds the provider key and the system must not have
                                  # one).  Set it only for a dev endpoint that requires a key of its
                                  # own -- the value is read from the environment at call time and is
                                  # never written anywhere.
    semantic_model: str = "bge-m3"   # dev: local ollama.  Official run: the embedder must sit
                                     # BEHIND the evaluation gateway (RULES.md line 36), which is
                                     # why the URL is a knob and not hard-coded.
    semantic_url: str = "http://127.0.0.1:11434/api/embed"
    semantic_topk: int = 60       # how many semantic hits enter the fusion.  Zero-call sweep:
                                  # 20/60/120 -> prompt_hit +? (measured in stage20)
    semantic_chars: int = 400     # characters of a turn that get embedded (cost control)
    semantic_batch: int = 16      # embedding calls are batched; one call per this many turns
    semantic_dim: int = 0         # 0 = do not send `dimensions`.  The gateway's qwen embedding wants
                                  # 2560 (qwen3.7-text-embedding default).  Verified through the real
                                  # gateway code: dim=2560 comes back and is billed at 0.500 CNY/Mtok.
    semantic_text_type: bool = False  # send the gateway's `text_type` (+ `instruct`): documents get
                                  # "document", queries get "query".  WITHOUT this the gateway
                                  # embeds the question as if it were a document, which is the wrong
                                  # half of an asymmetric retrieval model.  Default False keeps the
                                  # pre-existing local behaviour byte-for-byte.
    semantic_instruct: str = ("Retrieve past conversation turns needed to respond to the current "
                              "user message accurately.")
    semantic_timeout: int = 120
    semantic_natural: bool = True  # allow the semantic channel to serve the NATURAL board.
                                   # Default True = the behaviour `semantic_recall` had before this
                                   # knob existed.  False: the natural board neither queries the
                                   # channel nor EMBEDS for it (the embedding is lazy -- see
                                   # system._sem_list -- so it pays nothing at all).
                                   # Why the knob exists (2026-11-13): temporal_state_v2 already
                                   # carries the natural board's R side (+10.11 in 3 paired rounds),
                                   # while the extra material semantic adds there is the main source
                                   # of the combined fabrication rate (14/450 = 5.15% Wilson upper,
                                   # over the 5% qualification line).  Separating the two isolates
                                   # which mechanism earns the natural gain.

    # ------------------------------- temporal_state_v2: explicit event-state updates
    temporal_state_v2: bool = False  # EXPERIMENT (default OFF: every branch below is guarded, so the
                                  # index, the prompt and the score are byte-identical to B0 --
                                  # verified 809/809 prompt hashes).
                                  # Problem it fixes (natural board): B0 has no notion of an errand
                                  # being CANCELLED, COMPLETED or RESCHEDULED.  "下周日去体检" stays a
                                  # due anchor forever, so the engine keeps reminding him of
                                  # something he cancelled three turns later -- and on the natural
                                  # board that is scored as fabrication/insensitivity.
                                  # ON, six mechanisms, all text-derived (no labels, no persona data):
                                  #   1. an explicit cancel/complete in a clause means that clause
                                  #      creates NO fresh reminder;
                                  #   2. a reschedule ("改到周六") makes only the NEW date due;
                                  #   3. a later explicit state update closes the earlier due anchor
                                  #      whose event topic (person/object phrase) matches;
                                  #   4. the visible tail may close an event but never opens one;
                                  #   5. the natural board renders the due block AFTER the recent
                                  #      conversation, next to the reply point;
                                  #   6. a numbered place ("三号窗口") is not parsed as a day.
                                  # It does not touch recall, the budget, the candidate pool, the
                                  # gating policy, or any embedding path.
    tsv2_place_suffix: str = "窗口|柜台|楼|室|房|床|桌|车厢|线|门|厅|站台|通道"

    # ------------------------------------- long_render_v2: keep the sentence, not the prefix
    long_render_v2: bool = False  # EXPERIMENT (default OFF: every render call takes the old path and
                                  # the prompt is byte-identical to the current baseline -- verified
                                  # against the recorded runs for both boards).
                                  # ON, three changes in render.focus_text / render.render_turn:
                                  #   1. the sentence that matched is admitted BEFORE its context, so
                                  #      a tight allowance cannot spend itself on context and then
                                  #      clip away the very sentence the allowance existed for;
                                  #   2. the assistant's allowance is whatever the user's line does
                                  #      not need, instead of a fixed half each -- a long letter has a
                                  #      long user side and a short reply;
                                  #   3. no result is hard-sliced afterwards (the old path cut a
                                  #      Chinese sentence mid-way and lost its second half, which is
                                  #      exactly where a long letter keeps its fact).
                                  # This is the one render.py fix from the shared bundle that was
                                  # deliberately NOT migrated earlier: it changes the memory text of
                                  # both boards, so it needs its own A/B.

    # ------------------------------------- fact_memory_v2: atoms instead of one block per turn
    fact_memory_v2: bool = False  # EXPERIMENT (default OFF: the picks are rendered exactly as they
                                  # are today, so OFF is byte-identical to the current baseline).
                                  # The 9-slot wall: 长对话榜 renders ~9 history blocks, each one whole
                                  # turn capped at 520 characters, and 96.5% of the budget is spent.
                                  # ON: the SAME picked turns are broken into whole-sentence atoms
                                  # (original wording, no rewriting, no merging, no inferred causal
                                  # link) and the atom pool is packed into the same character budget,
                                  # every atom tagged with its own source turn.  The gain is that one
                                  # slot can now hold facts from several turns -- the unit of a slot
                                  # becomes "evidence" instead of "one letter".
                                  # Selection, budget, pool, policy and the due window are untouched.
    fmv2_max_atoms_per_turn: int = 3   # per-turn cap, so one long letter cannot monopolise the pool
    fmv2_min_atom_chars: int = 8       # ignore fragments too short to carry a fact
    fmv2_retired_guard: bool = True    # tightened retired-fact guard (2026-11-13).  The first version
                                       # only skipped a whole TURN when the entity chain said it was
                                       # corrected later, which left the measured leakage at 42.8%
                                       # (baseline 33.5%).  This version checks the ATOM: the concrete
                                       # values it carries (numbers, dates, clock, amounts) are looked
                                       # up in later turns, and if a later turn carries the same value
                                       # with a change/cancel/reschedule marker the atom is dropped --
                                       # even when the correcting turn never entered the pool.
    fmv2_span: int = 1                 # consecutive sentences per atom.  1 = the first version, which
                                       # lost 4.46 A on 长对话榜 while raising recall: `unused` exploded
                                       # (52->66) because a wall of isolated stamped sentences is
                                       # harder to read than a coherent letter.  2 keeps each atom's
                                       # neighbour so subject and predicate stay together.

    # ------------------------------- event_narrative_v2: same event -> ONE continuous account
    event_narrative_v2: bool = False  # EXPERIMENT (default OFF: the picks are rendered exactly as
                                  # they are today, so OFF is byte-identical to the current candidate).
                                  # Where this differs from everything already rejected:
                                  #   fact_memory_v2 (rejected, -4.46 / -6.59 A) SPLIT records into
                                  #   atoms and raised the number of source turns 17 -> 38; the model
                                  #   then used LESS of the prompt (`unused` +14, then +40).
                                  #   This does the opposite: the pick set is decided by the baseline
                                  #   code and then NOTHING is added, so the number of source turns is
                                  #   identical by construction.  Records that the dialogue shows to be
                                  #   one event are printed as ONE continuous account (original
                                  #   sentences, in turn order, each still marked with its own turn
                                  #   number) instead of as N separate stamped blocks.
                                  #   Fewer blocks, same evidence, more coherence -- the direction the
                                  #   five previous experiments point at.
                                  # It does not touch selection, the pool, the budget, policy, the due
                                  #   window, temporal_state_v2, or any embedding path.
    env2_min_shared: int = 2      # same-event test reuses the audited connector (>=2 shared
    env2_min_share: float = 0.25  # mid-frequency words covering >=25% of the shorter record)
    env2_max_members: int = 4

    # ------------------------------- evidence_packing: budget allocated per EVENT, not per turn
    evidence_packing_enabled: bool = False  # EXPERIMENT (default OFF -> byte-identical baseline).
                                  # What this is, and what it is not:
                                  #   * NOT a re-layout.  `event_narrative_v2` already proved that
                                  #     only re-arranging the same text costs 1.06 A on 长对话榜.
                                  #   * NOT more material.  `fact_memory_v2` already proved that
                                  #     raising the number of source turns costs 4.46-6.59 A.
                                  #   * It changes the ALLOCATION UNIT.  Today the loop hands each
                                  #     picked turn a fixed cap (520) in score order, so one long
                                  #     letter eats a slot while a 3-turn event chain is squeezed.
                                  #     With this on, turns that the dialogue shows to be ONE event
                                  #     are bundled first, each bundle gets a share of the same
                                  #     budget (head-position bonus x member count, mirrored from the
                                  #     shared QQA bundle's `packingBundles` weights), and the members
                                  #     inside are trimmed to that share instead of to 520.
                                  # Hard invariants enforced in code, not by hope:
                                  #     - the pick set and its order are the baseline's (`pick_set`)
                                  #     - the number of source turns may not exceed the baseline's
                                  #     - the rendered characters may not exceed the baseline's
                                  #     - singletons are emitted byte-identically to the baseline
                                  #     - no model call, no embedding, no new recall source
    ep_head_bonus: str = "1.7,1.25,1"   # weight multiplier by bundle rank band (first 8 / next 8 / rest)
    ep_member_cap_min: int = 120        # a member never gets less than this, or its bundle is dropped
    ep_bundle_max: int = 4              # same-event bundle size limit (matches the audited linker)

    # ---------------------------------------------------------- experiment switches
    attr_triple: bool = False     # EXPERIMENT (default OFF: the old path is unchanged).
                                  # ON: each history record also states [主体：本人/他人] and
                                  # [已发生 / 尚未发生], derived from the record text alone
                                  # (no labels, no extra data).  Targets the two largest B0
                                  # failure buckets: unused (95 units: fact present, answer
                                  # ignored it) and subject_confusion (14 units: subject moved).
                                  # Does NOT change budget, pool, reranking, or selection.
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
