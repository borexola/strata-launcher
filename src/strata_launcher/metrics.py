"""Turns one reading (the server's /health and /metrics, the PC's memory) into what the window shows.

Pure functions, so they are tested without a window and without Strata.
"""

from __future__ import annotations

GIB = 2**30
MIB = 2**20


def live_state(sample: dict) -> dict:
    """What the server is doing right now.

    kind: "stopped" (no server, no engine), "loading" (engine in memory, no answer yet), "idle", "busy", and for Basalt
    also "unloaded": its server answers, but no model is loaded (its engine ended, or it unloaded the model).
    """
    h = sample.get("health")
    m = sample.get("metrics") or {}
    live = m.get("live") or {}
    if not h:
        return {"kind": "loading" if sample.get("engine_pid") else "stopped"}
    if h.get("service") == "basalt" and h.get("loading"):        # Basalt answers while it loads; Strata only once loaded
        return {"kind": "loading", "model": str(h.get("model") or "the model"), "percent": h.get("percent"), "api_key": bool(h.get("api_key"))}
    if h.get("service") == "basalt" and h.get("loaded") is False:   # it answers, but there is no model to answer with
        return {"kind": "unloaded", "model": str(h.get("model") or "the model"), "api_key": bool(h.get("api_key"))}
    busy = bool(live.get("running")) or live.get("state") not in (None, "idle")
    out = {"kind": "busy" if busy else "idle", "model": str(h.get("model") or "the model"), "api_key": bool(h.get("api_key")),
           "has_metrics": bool(m), "denied": bool(sample.get("metrics_denied")),
           "slots": live.get("parallel") or (m.get("engine") or {}).get("conversation_cache_slots")}
    if not busy and (m.get("basalt") or {}).get("state") == "asleep":
        out["note"] = "asleep; it wakes at the next request"
    if not busy:
        return out
    phase = str(live.get("phase") or live.get("state") or "working")
    out.update(phase=phase, running=live.get("running") or 1, queued=live.get("queued") or 0,
               generated=live.get("generated") or 0, elapsed=float(live.get("elapsed_s") or 0),
               tok_s=live.get("tok_s") or live.get("tok_s_mean"),
               prompt_done=live.get("prompt_read"), prompt_total=live.get("prompt_total") or live.get("prompt_tokens"))
    return out


def ended(r: dict) -> float | None:
    """When a request in Basalt's /metrics finished. Its "time" is when it started: two answers of one slot follow each
    other only that way round, so the end is "time" plus "duration_s"."""
    at = r.get("time")
    if not isinstance(at, (int, float)) or at <= 0:
        return None
    took = r.get("duration_s")
    return float(at) + (float(took) if isinstance(took, (int, float)) and took > 0 else 0.0)


def answers_from_requests(requests) -> list[dict]:
    """The finished answers in /metrics, oldest first, in the same shape the engine log reader makes.

    The server's own one-token health checks are left out.
    """
    out = []
    for r in requests or []:
        if not isinstance(r, dict):
            continue
        tokens = r.get("output_tokens") or 0
        if tokens <= 1:
            continue
        ms = float(r.get("decode_ms") or 0)
        tps = r.get("decode_tok_s") or (tokens * 1000.0 / ms if ms > 0 else 0.0)
        read = r.get("prompt_read") or 0
        prompt_ms = float(r.get("prompt_ms") or 0)
        hit = r.get("hit_rate")
        out.append({"prompt": r.get("prompt_tokens") or 0, "reused": r.get("reused") or 0, "read": read,
                    "read_tps": read * 1000.0 / prompt_ms if prompt_ms > 0 else 0.0, "out": int(tokens), "ms": int(ms),
                    "tps": float(tps), "acc": r.get("drafts_accepted") or 0, "of": r.get("drafts_offered") or 0,
                    "hit": 100.0 * hit if isinstance(hit, (int, float)) else None,
                    "other": 100.0 * r["pcie_share"] if isinstance(r.get("pcie_share"), (int, float)) else None,
                    "wait_ms": None, "disk_mb": r.get("file_mb"), "faults": None, "files_mb": None,
                    "time": r.get("time") or 0, "id": r.get("id"), "ended": ended(r)})
    out.sort(key=lambda a: a["time"])
    return out


def cards(sample: dict) -> list[dict]:
    """The graphics cards: from the driver's tool when it runs, else the one card the server reports about."""
    gpus = [g for g in sample.get("gpus") or [] if g.get("total")]
    if gpus:
        return gpus
    m = sample.get("metrics") or {}
    hw, static = m.get("hardware") or {}, m.get("hardware_static") or {}
    if hw.get("cards"):                                      # Basalt reports every card
        return [dict(g) for g in hw["cards"]]
    if hw.get("gpu_mem_total"):
        return [{"index": 0, "name": short_gpu(str(static.get("gpu_name") or "Graphics card")),
                 "util": hw.get("gpu_util"), "used": hw.get("gpu_mem_used", 0) / MIB, "total": hw["gpu_mem_total"] / MIB,
                 "temp": hw.get("gpu_temp"), "power": hw.get("gpu_power")}]
    return []


def short_gpu(name: str) -> str:
    for word in ("NVIDIA ", "GeForce ", "AMD ", "Intel(R) ", " Ada Generation", " Graphics"):
        name = name.replace(word, " " if word.startswith(" ") else "")
    return " ".join(name.split()) or "Graphics card"


UNKNOWN_SHARE = "in use (the server does not say which card holds how much of the model)"


def strata_cards_used(gpu="", roles="") -> list[int] | None:
    """The cards Strata uses, by the driver's numbers, as the launcher's own Strata settings name them: "A role for
    each card" (1=main,0=helper: every card that is not off) or else "Cards to use" (0 or 0,1). None when the settings
    name none (Strata chooses then, and does not tell the launcher) or cannot be read."""
    used: list[int] = []
    roles, gpu = str(roles or "").strip(), str(gpu or "").strip()
    if roles:
        for part in roles.split(","):
            card, eq, role = part.partition("=")
            if not eq or not card.strip().isdigit():
                return None
            if role.strip().lower() in ("main", "helper"):
                used.append(int(card))
    elif gpu:
        for card in gpu.split(","):
            if not card.strip().isdigit():
                return None
            used.append(int(card))
    return sorted(set(used)) or None


def memory_picture(sample: dict, perf=None, strata_cards: list[int] | None = None) -> list[tuple[str, float, list[tuple[str, float, str]]]]:
    """Where the graphics memory and the RAM go, as bars: [(name, total GiB, [(label, GiB, colour key)])].

    The cards come from the driver, the model's parts from the engine (its /metrics, else its log), the RAM from
    the system. Colour keys: model, slots, other, file, free.

    Which card holds how much of the model: Basalt says it for every card by the card's number ("by_card"), so each
    bar shows its own card's figure, whichever card is the main one and however many there are.

    Strata does not: its engine counts the cards in an order of its own (Strata's server sets it: helpers first, the
    main card last, and without roles the faster card last), and its figures name "its 1st card", not a card the
    driver numbers. So on a computer with several cards the model's share is drawn on a card only when one card is in
    use (`strata_cards`, from strata_cards_used, names exactly one): then everything is on that card. Otherwise the
    cards Strata uses show what is in use and say that the model's share of it is not known, and a card Strata is told
    to leave alone shows plain use. Two cards of the same make get "Card N" in front of their name.
    """
    eng = (sample.get("metrics") or {}).get("engine") or {}
    running = bool(sample.get("engine_pid")) or bool(sample.get("health"))
    by_card = eng.get("by_card") if isinstance(eng.get("by_card"), dict) else None
    primary, both = eng.get("expert_cache_primary_mib"), eng.get("expert_cache_mib")
    g0 = primary / 1024 if primary else (both / 1024 if both else (getattr(perf, "gpu0_gib", None) if running else None))
    g1 = (both - primary) / 1024 if both and primary else (getattr(perf, "gpu1_gib", None) if running else None)
    if g1 is not None and g1 < 0.05:
        g1 = None
    slots = getattr(perf, "slots_gib", None) if running else None
    if slots is None and running and eng.get("slots_mib"):    # Basalt: its KV cache on the 1st card
        slots = eng["slots_mib"] / 1024
    shown = [g for g in cards(sample) if g.get("used") is not None]
    bars = []
    for i, g in enumerate(shown):
        used, total = g["used"] / 1024, g["total"] / 1024
        name = f"Card {g.get('index', i)} · {g['name']}" if len(shown) > 1 else g["name"]
        own = by_card.get(g.get("index", i)) if by_card and running else None
        if by_card and running:
            model = min(((own or {}).get("model_mib") or 0.0) / 1024, used)
            sl = min(((own or {}).get("kv_mib") or 0.0) / 1024, max(0.0, used - model))
        elif len(shown) > 1 and (g0 or g1):                  # Strata on a computer with several cards
            index = g.get("index", i)
            if strata_cards and len(strata_cards) == 1:      # one card in use: all of it is there
                mine = index == strata_cards[0]
                model = min(((g0 or 0.0) + (g1 or 0.0)) if mine else 0.0, used)
                sl = min((slots or 0.0) if mine else 0.0, max(0.0, used - model))
            elif strata_cards and index not in strata_cards:  # a card Strata is told to leave alone
                model = sl = 0.0
            else:                                            # which card holds which part: Strata does not say
                bars.append((name, total, [s for s in ((UNKNOWN_SHARE, used, "other"), ("free", max(0.0, total - used), "free")) if s[1] > 0.005]))
                continue
        else:
            model = min((g0 if i == 0 else None) or 0.0, used)
            sl = min((slots or 0.0) if i == 0 else 0.0, max(0.0, used - model))
        segs = [("the model", model, "model"), ("request slots", sl, "slots"),
                ("everything else", max(0.0, used - model - sl), "other"), ("free", max(0.0, total - used), "free")]
        bars.append((name, total, [s for s in segs if s[1] > 0.005]))
    if sample.get("ram_total"):
        total, avail = sample["ram_total"], sample.get("ram_avail") or 0.0
        locked, work, files = sample.get("eng_locked") or 0.0, sample.get("eng_work") or 0.0, sample.get("eng_files") or 0.0
        others = max(0.0, (total - avail) - locked - work)
        files = min(files, max(0.0, avail))
        segs = [("the model, locked by the engine", locked, "model"), ("the engine's working memory", work, "slots"),
                ("other programs", others, "other"), ("model files kept in memory", files, "file"),
                ("free", max(0.0, avail - files), "free")]
        bars.append(("RAM", total, [s for s in segs if s[1] > 0.005]))
    return bars


def model_parts(sample: dict, perf=None) -> str:
    """"The model's parts" in one line: how much of the model each card and the RAM hold. Basalt: every card by its
    number. Strata: "main card" and "2nd card" are the engine's own names; with several cards in the computer they
    are written as Strata's, because they need not be the driver's card 0 and card 1 (see memory_picture)."""
    eng = (sample.get("metrics") or {}).get("engine") or {}
    by_card = eng.get("by_card") if isinstance(eng.get("by_card"), dict) else None
    if by_card:
        parts = [f"card {index} {part['model_mib'] / 1024:.1f}" for index, part in sorted(by_card.items()) if part.get("model_mib")]
        if eng.get("ram_experts_mib"):
            parts.append(f"RAM {eng['ram_experts_mib'] / 1024:.1f}")
        return " + ".join(parts) + " GiB" if parts else "-"
    several = len([g for g in cards(sample) if g.get("used") is not None]) > 1
    first, second = ("Strata's 1st card", "the other cards it uses") if several else ("main card", "2nd card")
    rest = getattr(perf, "gpu1_gib", None)
    both, primary = eng.get("expert_cache_mib"), eng.get("expert_cache_primary_mib")
    if several and both and primary and both > primary:      # all cards together, from Strata's own figures: covers a 3rd and 4th card
        rest = (both - primary) / 1024
    parts = [f"{n} {g:.1f}" for g, n in ((getattr(perf, "gpu0_gib", None), first), (rest, second),
                                         (getattr(perf, "ram_gib", None), "RAM")) if g]
    total = getattr(perf, "total_gib", None)
    return ((f"{total:.1f} GiB = " if total else "") + " + ".join(parts) + " GiB") if parts else "-"


def link_speeds(sample: dict, perf=None) -> str:
    """How fast data reaches the cards. Basalt measures it for every card it uses: with several, each is named by its
    number, because the first card in the list need not be the main one. Strata gives one figure, for its main card."""
    eng = (sample.get("metrics") or {}).get("engine") or {}
    by_card = eng.get("by_card") if isinstance(eng.get("by_card"), dict) else {}
    links = [(index, part["link_gbps"]) for index, part in sorted(by_card.items()) if part.get("link_gbps")]
    if len(links) > 1:
        return " · ".join(f"card {index} {gbps:.1f}" for index, gbps in links) + " GB/s"
    one = links[0][1] if links else (getattr(perf, "pcie", None) or eng.get("link_gbps"))
    return f"{one:.1f} GB/s" if one else "-"


def ram_needed_note(sample: dict) -> str | None:
    """One sentence when memory is nearly used up, else None."""
    total, avail = sample.get("ram_total"), sample.get("ram_avail")
    if not total or avail is None:
        return None
    if avail < max(1.0, 0.04 * total):
        return f"Only {avail:.1f} GiB of RAM is free. Closing other programs helps."
    return None


def plural(n, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"
