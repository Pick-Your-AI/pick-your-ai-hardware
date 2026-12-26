#!/usr/bin/env python3
"""Recompute the proposed reference builds and assert the build-model fixtures.

For every record under catalog/proposed/build/ this derives the PCIe links, the
memory population and its rate, peak DRAM bandwidth, VRAM or unified memory,
the power budget and connector allocation, mechanical fit, validity and price
from the component records the build references. It fails when a build's stored
`derived`, `validity` or `price` block differs from the recomputation, when a
reference does not resolve to the expected kind, or when a fixture fails.
Standard library only; run from the repository root:

    python scripts/check_builds.py          # check (CI)
    python scripts/check_builds.py --write  # store recomputed blocks in the build files
"""
from __future__ import annotations

import copy
import json
import math
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PROPOSED = ROOT / "catalog" / "proposed"
BUILD_DIR = PROPOSED / "build"
GENERATED = ("derived", "validity", "price")

# Board, DRAM, storage, fans and NIC: an engineering estimate, not a measurement or a vendor figure.
PLATFORM_ALLOWANCE_W = {"desktop": 75, "workstation": 150, "server": 150}
HEADROOM_MIN_PCT = 10  # below this the build is conditional: CPU PPT is unpublished, GPU transients not modeled
FIT_TOLERANCE_MM = 1  # inch-defined form factors (12 x 13 in) are quoted as 304.8 or 305 mm
GT_PER_LANE = {3: 8, 4: 16, 5: 32}


# ---------- registry ----------
def load_registry():
    reg, offers = {}, {}
    for path in sorted(PROPOSED.glob("*/*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        rec = dict(doc["spec"], id=doc["id"], _kind=doc["kind"], _name=doc["name"])
        reg[doc["id"]] = rec
        if doc["kind"] == "offer":
            offers[doc["spec"]["item_ref"]] = doc["spec"]["price"]
    return reg, offers


REG, OFFERS = load_registry()


def get(ref, *kinds):
    rec = REG.get(ref)
    if rec is None:
        raise KeyError(f"unresolved reference {ref!r}")
    if kinds and rec["_kind"] not in kinds:
        raise KeyError(f"reference {ref!r} is a {rec['_kind']}, expected {'/'.join(kinds)}")
    return rec


def fv(fact):
    return fact.get("value") if isinstance(fact, dict) and "value" in fact else None


def path_get(obj, path):
    for k in path.split("."):
        obj = None if obj is None else obj.get(k)
    return obj


def num(x):
    """Integral floats become ints so stored JSON and derivation text read 256, not 256.0."""
    return int(x) if isinstance(x, float) and x.is_integer() else x


def r2(x):
    return num(math.floor(x * 100 + 0.5) / 100)


def s(x):
    return str(num(x))


def label(rec):
    if rec.get("vendor") or rec.get("model"):
        return f"{rec.get('vendor') or ''} {rec.get('model') or rec['id']}".strip()
    return rec.get("_name") or rec["id"]


def norm_socket(x):
    return re.sub(r"^fc(?=lga)", "", re.sub(r"[^a-z0-9]", "", str(x or "").lower()))


def one_way_gbps(gen, lanes):
    return r2(lanes * GT_PER_LANE[gen] * 1e9 * (128 / 130) / 8 / 1e9)


# ---------- condition predicates (board lane tables) ----------
def eval_pred(p, ctx):
    if "slot" in p:
        return p["slot"] in ctx["slots"]
    if "m2" in p:
        return p["m2"] in ctx["m2"]
    if "all" in p:
        return all(eval_pred(q, ctx) for q in p["all"])
    if "any" in p:
        return any(eval_pred(q, ctx) for q in p["any"])
    if "not" in p:
        return not eval_pred(p["not"], ctx)
    if "cpu_model_re" in p:
        return re.search(p["cpu_model_re"], ctx["cpu_model"]) is not None
    if "setting" in p:
        return ctx["settings"].get(p["setting"]) == p["equals"]
    raise ValueError(f"unknown predicate {p!r}")


# ---------- board power connector needs ----------
def board_power_needs(board, has_gpu):
    v = fv(board.get("power_connectors"))
    if v is None:
        return {"atx24": None, "unknown": [f"{label(board)} power connectors not in catalog"], "optional": []}
    if not isinstance(v, list):
        return {"atx24": v.get("atx_24pin", 1), "eps8": v.get("eps_8pin", 0) + v.get("eps_4pin", 0),
                "pcie8": v.get("pcie_aux", 0), "unknown": [], "optional": []}
    need = {"atx24": 0, "eps8": 0, "pcie8": 0, "unknown": [], "optional": []}
    for c in v:
        m = re.match(r"^(\d+)\s*x\s*", c, re.I)
        k = int(m.group(1)) if m else 1
        t = c.lower()
        if re.search(r"24-pin", t) and not re.search(r"4-pin to 24-pin", t):
            need["atx24"] += k
        elif re.search(r"8-pin (\+12v cpu|atx ?12v|12v auxiliary)", t):
            need["eps8"] += k
        elif re.search(r"pcie-to-cpu|8-pin pcie|6-pin pcie", t):
            need["pcie8"] += k
        elif not has_gpu and re.search(r"gfx|graphics", t):
            need["optional"].append(c)
        else:
            need["unknown"].append(f"{label(board)} connector '{c}' has no PSU-side mapping")
    if need["atx24"] == 0:
        need["unknown"].append(f"{label(board)} main power connector not in catalog")
    return need


# ---------- price ----------
def price_amount(fact):
    """Amount of a price fact: new records use {amount, currency, price_type, availability}; board records a bare USD number."""
    v = fv(fact)
    return v.get("amount") if isinstance(v, dict) else v if isinstance(v, (int, float)) else None


def price_line(item, ref, rec, qty):
    # An offer takes precedence even when the seller did not publish an amount.
    f = OFFERS.get(ref) or (rec or {}).get("price") or {}
    amount = price_amount(f)
    if amount is None:
        why = f.get("note") or ("no price fact" if rec else "part not selected")
        return {"item": item, "ref": ref, "qty": qty, "unit_usd": None, "price_type": None,
                "source_uri": f.get("source_uri"), "checked_at": f.get("checked_at"), "availability": None,
                "missing": f"{item}: {label(rec) if rec else 'not selected'} ({why})"}
    v = f["value"] if isinstance(f["value"], dict) else {}
    return {"item": item, "ref": ref, "qty": qty, "unit_usd": amount, "price_type": v.get("price_type", "offer"),
            "source_uri": f.get("source_uri"), "checked_at": f.get("checked_at"), "availability": v.get("availability")}


def price_summary(lines):
    missing = [line["missing"] for line in lines if "missing" in line]
    known = r2(sum(line["unit_usd"] * line["qty"] for line in lines if line["unit_usd"] is not None))
    if missing:
        status = "partial"
    elif any(line["price_type"] != "offer" for line in lines):
        status = "complete_reference"
    else:
        status = "complete"
    return {"status": status, "currency": "USD", "total": None if missing else known, "known_subtotal": known,
            "missing": missing, "lines": [{k: v for k, v in line.items() if k != "missing"} for line in lines]}


def grouped(refs):
    counts = {}
    for r in refs:
        counts[r] = counts.get(r, 0) + 1
    return counts.items()


# ---------- DIY evaluation ----------
def evaluate_diy(build):
    reasons, unknowns, warnings = [], [], []
    P, S = build["parts"], build["settings"]
    board_ref = P["board"]
    board, cpu = get(board_ref, "motherboard"), get(P["cpu"]["ref"], "cpu")
    cpu_count = P["cpu"].get("count", 1)
    bindings = build.get("condition_bindings", {})

    def unknown(name, blocks):
        unknowns.append({"name": name, "blocks": blocks})

    # compatibility
    b_sock, c_sock = norm_socket(fv(board["socket"])), norm_socket(fv(cpu["socket"]))
    if not (c_sock in b_sock or b_sock in c_sock):
        reasons.append(f"socket mismatch: board {fv(board['socket'])} vs CPU {fv(cpu['socket'])}")
    sockets = fv(board.get("sockets_count"))
    if sockets is None:
        unknown("board CPU socket count not in catalog", True)
    elif cpu_count > sockets:
        reasons.append(f"{cpu_count} CPUs on a {sockets}-socket board")
    sup = fv(board.get("cpu_support"))
    support = "; ".join(sup if isinstance(sup, list) else [] if sup is None else [sup])
    if P["cpu"]["support_match"] not in support:
        reasons.append(f"board CPU support list '{support}' does not include '{P['cpu']['support_match']}'")
    tdp_max, tdp = fv(board.get("cpu_tdp_max")), num(fv(cpu["tdp"]))
    if isinstance(tdp_max, (int, float)) and tdp > tdp_max:
        reasons.append(f"CPU TDP {s(tdp)} W exceeds board limit {s(tdp_max)} W")

    # memory
    mod, n, bm = get(P["memory"]["module"], "memory_module"), P["memory"]["modules"], board["memory"]
    ch_wired = fv(bm["channels_per_socket"]) * (sockets or 1)
    cpu_ch = fv(cpu.get("memory_channels"))
    ch_usable = min(ch_wired, cpu_ch * cpu_count) if cpu_ch else ch_wired
    mod_type, board_type = fv(mod["module_type"]), str(fv(bm["type"]))
    type_ok = bool(re.search(r"UDIMM", board_type, re.I)) if mod_type == "UDIMM" else bool(re.search(r"RDIMM|Registered", board_type, re.I))
    if not type_ok:
        reasons.append(f"{mod_type} module on a board that takes '{board_type}'")
    if n > fv(bm["dimm_slots"]):
        reasons.append(f"{n} modules exceed {fv(bm['dimm_slots'])} DIMM slots")
    ch_pop = min(n, ch_usable)
    dpc = num(n / ch_pop)
    if not isinstance(dpc, int):
        reasons.append(f"unbalanced population: {n} modules over {ch_pop} channels")
    board_dpc = fv(bm.get("dimms_per_channel"))
    if dpc > (board_dpc if board_dpc is not None else 1):
        reasons.append(f"{s(dpc)} DIMMs per channel exceeds board's {board_dpc}")
    ranks = fv(mod["ranks"])
    limits = [{"by": "module rating", "mt_s": fv(mod["rated_mts"]), "ref": P["memory"]["module"]}]
    board_row = False
    for rr in P["memory"]["rate_rows"]:
        src = get(rr["ref"], "cpu", "motherboard")
        rows = fv(path_get(src, rr["path"]))
        row = rows[rr["row"]] if rows and 0 <= rr["row"] < len(rows) else None
        where = f"{rr['ref']}[{rr['row']}]"
        if not row:
            reasons.append(f"rate row {rr['ref']} {rr['path']}[{rr['row']}] missing")
            continue
        mt = row.get("speed_mts", row.get("mt_s"))
        row_dpc = row.get("dimms_per_channel", row.get("dpc"))
        if row.get("oc"):
            reasons.append(f"rate row {where} is an overclock rate")
        if row_dpc is not None and row_dpc != dpc:
            reasons.append(f"rate row {where} is for {row_dpc}DPC, population is {s(dpc)}DPC")
        row_dimms = row.get("dimms_total", row.get("dimms"))
        if row_dimms is not None and row_dimms != n:
            reasons.append(f"rate row {where} is for {row_dimms} DIMMs, population is {n}")
        rk = "any" if row.get("ranks") is None else str(row["ranks"])
        if rk == "1R" and ranks > 1:
            reasons.append(f"rate row {where} is for 1R modules, module is {ranks}R")
        if rk == "2R" and ranks != 2:
            reasons.append(f"rate row {where} is for 2R modules, module is {ranks}R")
        is_board = src["_kind"] == "motherboard"
        board_row = board_row or is_board
        limits.append({"by": "board table" if is_board else "CPU vendor table", "mt_s": mt, "ref": f"{rr['ref']} {rr['path']}[{rr['row']}]"})
    if not board_row:
        unknown(f"board-validated memory rate for {label(mod)} on {label(board)} (board publishes no non-OC rate table; QVL not checked; CPU vendor rate used)", False)
    rate = min(lim["mt_s"] for lim in limits)
    payload = fv(mod["payload_bits"])
    cap_gb = n * fv(mod["capacity_gb"])
    max_cap = fv(bm.get("max_capacity"))
    if isinstance(max_cap, (int, float)) and cap_gb > max_cap:
        reasons.append(f"{cap_gb} GB exceeds board maximum {s(max_cap)} GB")
    bw = r2(ch_pop * rate * (payload / 8) / 1000)
    limit_text = ", ".join(f"{lim['by']} {s(lim['mt_s'])}" for lim in limits)
    memory = {
        "module": P["memory"]["module"], "modules": n, "capacity_gb": cap_gb, "ranks_per_module": ranks, "type": mod_type,
        "channels_wired": ch_wired, "channels_cpu": cpu_ch, "channels_populated": ch_pop, "dimms_per_channel": dpc,
        "rate_mts": rate, "rate_limits": limits, "peak_bandwidth_gbs": bw,
        "derivation": f"{n} x {s(fv(mod['capacity_gb']))} GB {ranks}R {mod_type} over {ch_pop} of {ch_wired} wired channels ({s(dpc)}DPC); "
                      f"rate = min({limit_text}) = {s(rate)} MT/s; "
                      f"peak = {ch_pop} x {s(rate)} MT/s x {s(payload / 8)} B = {s(bw)} GB/s",
    }

    # PCIe lanes
    gpus = [dict(g, rec=get(g["ref"], "gpu")) for g in P["gpus"]]
    m2 = P.get("m2") or []
    # Lane predicates only see sets, so check for duplicate assignments first.
    for kind, devices in (("PCIe", gpus), ("M.2", m2)):
        for slot, count in grouped(device["slot"] for device in devices):
            if count > 1:
                reasons.append(f"{count} devices assigned to {kind} slot {slot}")
    ctx = {"slots": {g["slot"] for g in gpus}, "m2": {m["slot"] for m in m2},
           "cpu_model": cpu.get("model") or "", "settings": S}

    def slot_of(sid):
        for x in board["pcie_slots"]:
            if x["value"]["id"] == sid:
                return x["value"]
        raise KeyError(f"slot {sid} not on {board_ref}")

    def link_for(sid):
        sl = slot_of(sid)
        lanes, gen, applied = sl["electrical_lanes"], sl["gen"], []
        for c in sl.get("conditional") or []:
            pred = bindings.get(c["when"])
            if pred is None:
                unknown(f"lane condition '{c['when']}' on {label(board)} {sid} has no binding", True)
                continue
            if not eval_pred(pred, ctx):
                continue
            w = 0 if c.get("state") == "disabled" else (c["lanes"] if c.get("lanes") is not None else c.get("width"))
            if w is not None:
                lanes = min(lanes, w)
            if c.get("gen"):
                gen = min(gen, c["gen"])
            applied.append(c["when"])
        return {"lanes": lanes, "gen": gen, "root": sl["root"], "mechanical": sl["mechanical"],
                "position": sl.get("atx_position"), "applied": applied}

    gpu_links = []
    for i, g in enumerate(gpus):
        lk, gp = link_for(g["slot"]), fv(g["rec"]["pcie"])
        lanes, gen = min(lk["lanes"], gp["lanes"]), min(lk["gen"], gp["gen"])
        if lanes == 0:
            reasons.append(f"GPU {i + 1} ({g['slot']}) is in a slot that is disabled in this configuration ({'; '.join(lk['applied'])})")
        cpu_direct = lk["root"] == "CPU"
        if not cpu_direct and lanes > 0:
            warnings.append(f"GPU {i + 1} ({g['slot']}) hangs off the {lk['root']}: Gen{gen} x{lanes} shares the chipset uplink and is not a CPU x16 path")
        if cpu_direct and 0 < lanes < gp["lanes"]:
            why = f" because: {'; '.join(lk['applied'])}" if lk["applied"] else ""
            warnings.append(f"GPU {i + 1} ({g['slot']}) links at Gen{gen} x{lanes}{why}")
        gpu_links.append({"gpu": g["ref"], "slot": g["slot"], "root": lk["root"], "mechanical": lk["mechanical"], "gen": gen,
                          "lanes": lanes, "cpu_direct": cpu_direct, "counts_as_cpu_x16": cpu_direct and lanes == 16,
                          "one_way_gbs": one_way_gbps(gen, lanes) if lanes else 0, "conditions_applied": lk["applied"]})
    m2_links = []
    for m in m2:
        get(m["ref"], "storage")
        sl = next((x["value"] for x in board["m2_slots"] if x["value"]["id"] == m["slot"]), None)
        if sl is None:
            raise KeyError(f"M.2 slot {m['slot']} not on {board_ref}")
        m2_links.append({"slot": m["slot"], "device": m["ref"], "root": sl["root"], "lanes": sl["electrical_lanes"], "gen": sl["gen"]})
    cpu_gpu_lanes = sum(g["lanes"] for g in gpu_links if g["cpu_direct"])
    cpu_lanes_used = cpu_gpu_lanes + sum(m["lanes"] for m in m2_links if m["root"] == "CPU")
    usable = fv(cpu.get("pcie_lanes_cpu_usable"))
    cpu_lanes_usable = (usable if usable is not None else fv(cpu.get("pcie_lanes_cpu_total"))) * cpu_count
    if cpu_lanes_used > cpu_lanes_usable:
        reasons.append(f"CPU-direct lanes in use {cpu_lanes_used} exceed {cpu_lanes_usable} usable")
    pcie = {
        "gpus": gpu_links, "m2": m2_links, "cpu_direct_gpu_lanes": cpu_gpu_lanes,
        "chipset_gpu_lanes": sum(g["lanes"] for g in gpu_links if not g["cpu_direct"]),
        "cpu_lanes_used": cpu_lanes_used, "cpu_lanes_usable": cpu_lanes_usable,
        "derivation": "; ".join(f"GPU{i + 1} {g['slot']}: {g['root']} Gen{g['gen']} x{g['lanes']} = {s(g['one_way_gbs'])} GB/s one way"
                                for i, g in enumerate(gpu_links)) or "no GPUs",
    }

    # accelerator memory: dedicated VRAM pools are separate from host RAM and from each other
    per_gpu = [fv(g["rec"]["vram_gb"]) for g in gpus]
    vram = sum(per_gpu)
    accel = {"dedicated_vram_gb": vram, "per_gpu_vram_gb": per_gpu, "unified_pool_gb": 0, "host_ram_gb": cap_gb,
             "total_memory_gb": vram + cap_gb,
             "derivation": f"{' + '.join(s(v) for v in per_gpu) or 0} GB VRAM (separate pools, not one pool); host {cap_gb} GB"}

    # mechanical
    case = get(P["case"], "chassis") if P.get("case") else None
    cooler = get(P["cooler"], "cooler") if P.get("cooler") else None
    psu = get(P["psu"]["ref"], "psu")
    occupied = [{"slot": g["slot"], "position": link_for(g["slot"])["position"]} for g in gpu_links]
    mech = []
    for i, g in enumerate(gpus):
        p = occupied[i]["position"]
        c = fv(g["rec"].get("clearance_slots"))
        c = c if c is not None else fv(g["rec"].get("thickness_slots"))
        if p is None:
            unknown(f"{label(board)} slot {g['slot']} physical position not in catalog", len(gpus) > 1)
            mech.append({"gpu": g["ref"], "slot": g["slot"], "position": None, "clearance_slots": c, "span": None, "conflicts": []})
            continue
        # Fractional clearance (for example 2.5 slots) still intrudes into the last partial slot.
        span = [p, p + math.ceil(c) - 1]
        conflicts = [o["slot"] for j, o in enumerate(occupied) if j != i and o["position"] is not None and p < o["position"] <= span[1]]
        if conflicts:
            reasons.append(f"GPU {i + 1} in {g['slot']} needs {s(c)} slots of clearance (positions {span[0]}-{s(span[1])}) but {', '.join(conflicts)} is occupied inside that span")
        if case and span[1] > fv(case["expansion_slots"]):
            reasons.append(f"GPU {i + 1} in {g['slot']} spans to slot {s(span[1])}, case has {fv(case['expansion_slots'])}")
        if re.match(r"passive", str(fv(g["rec"].get("thermal")) or ""), re.I):
            reasons.append(f"GPU {i + 1} ({label(g['rec'])}) is passively cooled and needs vendor-qualified chassis airflow; a DIY tower is not qualified")
        mech.append({"gpu": g["ref"], "slot": g["slot"], "position": p, "clearance_slots": c, "span": span, "conflicts": conflicts})
    case_fit = {}
    if case:
        dims, max_b = fv(board.get("dimensions_mm")), fv(case["max_board_mm"])
        case_fit["board"] = bool(dims) and dims["w"] <= max_b["w"] + FIT_TOLERANCE_MM and dims["d"] <= max_b["d"] + FIT_TOLERANCE_MM
        if not case_fit["board"]:
            reasons.append(f"board {(dims or {}).get('w')} x {(dims or {}).get('d')} mm exceeds case limit {max_b['w']} x {max_b['d']} mm")
        case_fit["psu_length"] = fv(psu["length_mm"]) <= fv(case["max_psu_length_mm"])
        if not case_fit["psu_length"]:
            reasons.append(f"PSU length {s(fv(psu['length_mm']))} mm exceeds case limit {s(fv(case['max_psu_length_mm']))} mm")
        case_fit["gpu_length"] = all(fv(g["rec"]["length_mm"]) <= fv(case["max_gpu_length_mm"]) for g in gpus)
        if not case_fit["gpu_length"]:
            reasons.append(f"a GPU is longer than the case limit {s(fv(case['max_gpu_length_mm']))} mm")
    else:
        unknown("case not selected: GPU length/clearance, PSU length, board size and expansion-slot count unverified", True)
    if cooler:
        if not any(norm_socket(x) == c_sock or norm_socket(x) in b_sock for x in fv(cooler["sockets"])):
            reasons.append(f"cooler {label(cooler)} does not list socket {fv(cpu['socket'])}")
        if case and fv(cooler["cooler_type"]) == "air" and fv(cooler["height_mm"]) > fv(case["max_cooler_height_mm"]):
            reasons.append(f"cooler height {s(fv(cooler['height_mm']))} mm exceeds case limit {s(fv(case['max_cooler_height_mm']))} mm")
        if case and fv(cooler["cooler_type"]) == "aio" and fv(cooler["radiator_mm"]) not in fv(case["top_radiator_mm"]):
            reasons.append(f"case has no top mount for a {s(fv(cooler['radiator_mm']))} mm radiator")
        case_fit["cooler"] = True
    else:
        unknown(f"CPU cooler for {fv(cpu['socket'])} not selected", True)
    mechanical = {"gpus": mech, "case_fit": case_fit}

    # power and connectors
    gpu_w = num(sum(fv(g["rec"]["board_power_w"]) for g in gpus))
    cpu_w = num(tdp * cpu_count)
    allowance = PLATFORM_ALLOWANCE_W[S["class"]]
    demand = gpu_w + cpu_w + allowance
    volts = S["input_voltage_v"]
    row = next((x for x in fv(psu["continuous_w"]) if x["input_v_min"] <= volts <= x["input_v_max"]), None)
    psu_w = row["watts"] * P["psu"].get("count", 1) if row else 0
    if not row:
        reasons.append(f"{label(psu)} has no rating at {volts} V input")
    floor = fv(gpus[0]["rec"].get("required_system_power_w")) if len(gpus) == 1 else None
    if floor is not None and psu_w < floor:
        reasons.append(f"GPU vendor requires a {floor} W system PSU, PSU gives {psu_w} W")
    if psu_w and demand > psu_w:
        reasons.append(f"power demand {demand} W (GPU {gpu_w} + CPU {cpu_w} + platform {allowance}) exceeds PSU continuous {psu_w} W at {volts} V")
    headroom = psu_w - demand
    headroom_pct = r2(100 * headroom / psu_w) if psu_w else None
    if psu_w and headroom >= 0 and headroom_pct < HEADROOM_MIN_PCT:
        unknown(f"power headroom {headroom} W ({s(headroom_pct)}%) under 10%: CPU package power limit (PPT) is unpublished and GPU transients are not modeled", True)

    conn = fv(psu["connectors"])
    v12 = [dict(x, used=False) for x in conn["v12x6_cables"]]
    pc = sorted(({"heads": h, "used": False} for h in conn["pcie8_cables"]), key=lambda x: x["heads"])
    alloc, unrated = [], []
    order = sorted(range(len(gpus)), key=lambda i: -fv(gpus[i]["rec"]["board_power_w"]))
    for i in order:
        g = gpus[i]
        opts = fv(g["rec"].get("power_options"))
        if not opts:
            unknown(f"{label(g['rec'])} power connector not published", True)
            continue
        done = None
        for o in opts:
            if o.get("v12x6"):
                cable = next((x for x in v12 if not x["used"] and x.get("rated_w") is not None and x["rated_w"] >= o["min_cable_w"]), None) \
                    or next((x for x in v12 if not x["used"] and x.get("rated_w") is None), None)
                if cable:
                    cable["used"] = True
                    if cable.get("rated_w") is None:
                        unrated.append(f"GPU {i + 1} needs {o['min_cable_w']} W")
                    rated = f", {cable['rated_w']} W" if cable.get("rated_w") else ""
                    done = f"GPU{i + 1}: 1x 12V-2x6 ({cable['kind']}{rated})"
                    break
            elif o.get("pcie8_cables"):
                free = [x for x in pc if not x["used"]]
                if len(free) >= o["pcie8_cables"]:
                    for x in free[: o["pcie8_cables"]]:
                        x["used"] = True
                    done = f"GPU{i + 1}: {o['pcie8_cables']} separate PCIe 8-pin cables"
                    break
        if done:
            alloc.append(done)
        else:
            reasons.append(f"PSU {label(psu)} lacks connectors for GPU {i + 1} ({label(g['rec'])}): needs {json.dumps(opts, separators=(',', ':'))}")
    if unrated:
        unknown(f"{label(psu)} 12V-2x6 cable power class not published ({'; '.join(unrated)})", True)
    bn = board_power_needs(board, len(gpus) > 0)
    for u in bn["unknown"]:
        unknown(u, True)
    if bn["atx24"] is not None:
        heads = sum(x["heads"] for x in pc if not x["used"])
        if bn["atx24"] > conn["atx24"]:
            reasons.append(f"board needs {bn['atx24']} ATX 24-pin, PSU has {conn['atx24']}")
        if bn["eps8"] > conn["eps8_cables"]:
            reasons.append(f"board needs {bn['eps8']} 8-pin CPU/ATX12V cables, PSU ships {conn['eps8_cables']}")
        if bn["pcie8"] > heads:
            reasons.append(f"board needs {bn['pcie8']} PCIe 8/6-pin plugs, {heads} left after GPUs")
        opt = f"; not needed without GPU: {', '.join(bn['optional'])}" if bn["optional"] else ""
        alloc.append(f"board: {bn['atx24']}x 24-pin, {bn['eps8']}x EPS 8-pin, {bn['pcie8']}x PCIe plug{opt}")
    power = {
        "gpu_w": gpu_w, "cpu_w": cpu_w, "platform_allowance_w": allowance, "demand_w": demand,
        "psu": P["psu"]["ref"], "psu_input_v": volts, "psu_continuous_w": psu_w, "headroom_w": headroom, "headroom_pct": headroom_pct,
        "gpu_vendor_min_system_psu_w": floor, "connectors": alloc,
        "derivation": f"{' + '.join(s(fv(g['rec']['board_power_w'])) for g in gpus) or 0} W GPU + {cpu_count} x {s(tdp)} W CPU TDP + "
                      f"{allowance} W platform (estimate) = {demand} W vs {psu_w} W continuous at {volts} V",
    }

    lines = [
        price_line("board", board_ref, board, 1),
        price_line("CPU", P["cpu"]["ref"], cpu, cpu_count),
        price_line("memory", P["memory"]["module"], mod, n),
        *(price_line("GPU", ref, get(ref), q) for ref, q in grouped(g["ref"] for g in gpus)),
        price_line("PSU", P["psu"]["ref"], psu, P["psu"].get("count", 1)),
        price_line("case", P.get("case"), case, 1),
        price_line("CPU cooler", P.get("cooler"), cooler, 1),
        *(price_line("storage", ref, get(ref), q) for ref, q in grouped(m["ref"] for m in m2)),
    ]
    derived = {"memory": memory, "pcie": pcie, "accelerator_memory": accel, "mechanical": mechanical, "power": power}
    return finish(derived, reasons, unknowns, warnings, build.get("requirements"), price_summary(lines))


# ---------- prebuilt evaluation ----------
def evaluate_prebuilt(build):
    reasons, unknowns, warnings = [], [], []
    F = build["system_facts"]
    sys_ref = build["parts"]["system"]
    system = get(sys_ref, "system")
    if build["parts"].get("soc"):
        get(build["parts"]["soc"], "cpu")

    def fact(k):
        return fv(F.get(k))

    # one line for the whole system: its GPUs, CPUs and memory are never priced again
    lines = [price_line("system", sys_ref, system, 1)]
    if fact("unified_memory_gb") is not None:
        pool = fact("unified_memory_gb")
        bw = fact("memory_bandwidth_gbs")
        bw_derivation = f"vendor-stated {s(bw) if bw is not None else 'null'} GB/s"
        if bw is None and fact("memory_bus_bits") is not None:
            bw = r2(fact("memory_bus_bits") / 8 * fact("memory_mts") / 1000)
            bw_derivation = f"{fact('memory_bus_bits')}-bit bus x {fact('memory_mts')} MT/s / 8 = {s(bw)} GB/s"
        cap = fact("gpu_allocatable_max_gb")
        if cap is not None and cap > pool:
            reasons.append(f"GPU allocation cap {cap} GB exceeds the {pool} GB pool")
        if cap is None:
            unknowns.append({"name": "GPU-allocatable share of the unified pool (runtime/BIOS dependent; not published as a fixed cap)", "blocks": False})
        if F["unified_memory_gb"]["basis"] != "published":
            unknowns.append({"name": f"memory size at this price is {F['unified_memory_gb']['basis']} ({F['unified_memory_gb'].get('note')})", "blocks": False})
        cap_note = f"; GPU cap {cap} GB is inside it, not added" if cap is not None else ""
        derived = {
            "memory": {"kind": "unified", "capacity_gb": pool, "peak_bandwidth_gbs": bw, "derivation": bw_derivation},
            "accelerator_memory": {"dedicated_vram_gb": 0, "per_gpu_vram_gb": [], "unified_pool_gb": pool, "gpu_allocatable_max_gb": cap,
                                   "host_ram_gb": 0, "total_memory_gb": pool,
                                   "derivation": f"one {pool} GB pool shared by CPU and GPU, counted once{cap_note}"},
            "power": {"psu_w": fact("psu_w"), "note": "vendor-integrated power path"},
        }
    else:
        gpus = [get(g["ref"], "gpu") for g in fact("gpus") for _ in range(g["count"])]
        cpus = [get(c["ref"], "cpu") for c in fact("cpus") for _ in range(c["count"])]
        per_gpu = [fv(g["vram_gb"]) for g in gpus]
        unknowns.append({"name": "host DIMM population of the fixed configuration (capacity, channels, MT/s) not captured, so host bandwidth is unknown", "blocks": False})
        pn = fact("psu_nameplate")
        unknowns.append({"name": "PSU redundancy mode (N+N or N+1) not captured; usable continuous power unknown", "blocks": False})
        derived = {
            "memory": {"kind": "host DRAM", "capacity_gb": None, "peak_bandwidth_gbs": None,
                       "channels_cpu": [fv(c["memory_channels"]) for c in cpus], "derivation": "unknown: DIMM population not captured"},
            "accelerator_memory": {"dedicated_vram_gb": sum(per_gpu), "per_gpu_vram_gb": per_gpu, "unified_pool_gb": 0, "host_ram_gb": None,
                                   "total_memory_gb": None, "derivation": f"{' + '.join(s(v) for v in per_gpu)} GB VRAM; host RAM unknown"},
            "power": {"gpu_w": num(sum(fv(g["board_power_w"]) for g in gpus)), "cpu_w": num(sum(fv(c["tdp"]) for c in cpus)),
                      "psu_nameplate_w": pn["count"] * pn["watts"],
                      "note": "vendor-qualified system; nameplate includes redundancy, so no headroom is computed"},
            "gpus": [g["id"] for g in gpus], "cpus": [c["id"] for c in cpus],
        }
    return finish(derived, reasons, unknowns, warnings, build.get("requirements"), price_summary(lines))


def finish(derived, reasons, unknowns, warnings, requirements, price):
    status = "invalid" if reasons else "conditional" if any(u["blocks"] for u in unknowns) else "valid"
    return {"derived": derived, "validity": {"status": status, "reasons": reasons, "unknowns": unknowns,
                                             "warnings": warnings, "requirements": requirements or []}, "price": price}


def evaluate(spec):
    return evaluate_prebuilt(spec) if spec["build_kind"] == "prebuilt" else evaluate_diy(spec)


# ---------- run ----------
def load_builds():
    out = {}
    for path in sorted(BUILD_DIR.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        out[doc["id"]] = (path, doc)
    return out


BUILDS = load_builds()


def variant(bid, mutate):
    spec = copy.deepcopy(BUILDS[bid][1]["spec"])
    mutate(spec)
    return evaluate(spec)


def has(items, pattern):
    rx = re.compile(pattern)
    return any(rx.search(x if isinstance(x, str) else x["name"]) for x in items)


def fixtures(R):
    def g2(r):
        return r["derived"]["pcie"]["gpus"][1]

    def m2_proart(b):
        b["parts"]["m2"] = [m for m in b["parts"]["m2"] if m["slot"] != "M.2_2"]

    def hero(b):
        b["parts"]["gpus"].append({"ref": "nvidia-rtx-3090-fe", "slot": "PCIEX16_2"})
        b["parts"]["m2"].append({"slot": "M.2_2", "ref": "samsung-990-pro-2tb"})

    def m2_lane_steal():
        assert g2(R["b03-am5-2x3090-m2-shares-lanes"])["lanes"] == 4
        assert g2(variant("b03-am5-2x3090-m2-shares-lanes", m2_proart))["lanes"] == 8
        assert g2(R["b02-am5-2x5090-x8x8"])["lanes"] == 8
        h = variant("b01-am5-1x5090", hero)
        assert g2(h)["lanes"] == 0 and h["validity"]["status"] == "invalid"

    def chipset_slot():
        def move(b):
            b["parts"]["gpus"][1]["slot"] = "PCIEX16(G4)"
        r = variant("b02-am5-2x5090-x8x8", move)
        g = g2(r)
        assert (g["root"], g["mechanical"], g["lanes"], g["gen"]) == ("chipset", 16, 4, 4), g
        assert g["cpu_direct"] is False and g["counts_as_cpu_x16"] is False
        assert r["derived"]["pcie"]["cpu_direct_gpu_lanes"] == 16 and r["derived"]["pcie"]["chipset_gpu_lanes"] == 4
        assert has(r["validity"]["warnings"], r"not a CPU x16 path")

    def channels_8_vs_12():
        a, b = R["b06-epyc-9555-12ch"]["derived"]["memory"], R["b07-epyc-9555-8ch"]["derived"]["memory"]
        assert BUILDS["b06-epyc-9555-12ch"][1]["spec"]["parts"]["cpu"]["ref"] == BUILDS["b07-epyc-9555-8ch"][1]["spec"]["parts"]["cpu"]["ref"]
        assert a["rate_mts"] == b["rate_mts"] and a["channels_populated"] == 12 and b["channels_populated"] == 8
        assert abs(b["peak_bandwidth_gbs"] / a["peak_bandwidth_gbs"] - 2 / 3) < 1e-12, (b["peak_bandwidth_gbs"], a["peak_bandwidth_gbs"])

        def twelve(x):
            x["parts"]["memory"]["modules"] = 12
        assert variant("b07-epyc-9555-8ch", twelve)["validity"]["status"] == "invalid"

    def two_dpc():
        two = R["b08-epyc-moe-offload-2dpc"]["derived"]["memory"]

        def one(b):
            b["parts"]["memory"]["modules"] = 12
            b["parts"]["memory"]["rate_rows"][1]["row"] = 0

        def wrong(b):
            b["parts"]["memory"]["rate_rows"][1]["row"] = 0
        assert two["dimms_per_channel"] == 2 and two["rate_mts"] == 4000
        one_rate = variant("b08-epyc-moe-offload-2dpc", one)["derived"]["memory"]["rate_mts"]
        assert one_rate == 5200 and two["rate_mts"] < one_rate
        assert has(variant("b08-epyc-moe-offload-2dpc", wrong)["validity"]["reasons"], r"1DPC, population is 2DPC")
        assert R["b03-am5-2x3090-m2-shares-lanes"]["derived"]["memory"]["rate_mts"] == 3600
        assert R["b02-am5-2x5090-x8x8"]["derived"]["memory"]["rate_mts"] == 5600
        assert R["b03-am5-2x3090-m2-shares-lanes"]["derived"]["memory"]["peak_bandwidth_gbs"] == 57.6

    def shared_memory():
        a = R["b09-strix-halo-128"]["derived"]["accelerator_memory"]
        assert a["total_memory_gb"] == 128 and a["dedicated_vram_gb"] == 0 and a["unified_pool_gb"] == 128
        assert a["gpu_allocatable_max_gb"] <= a["unified_pool_gb"] and a["total_memory_gb"] != 128 + 96
        assert R["b09-strix-halo-128"]["derived"]["memory"]["peak_bandwidth_gbs"] == 256
        assert R["b10-dgx-spark"]["derived"]["accelerator_memory"]["total_memory_gb"] == 128
        assert R["b11-mac-studio-m5-ultra"]["derived"]["accelerator_memory"]["total_memory_gb"] == 96

    def psu_fails():
        def small(b):
            b["parts"]["psu"]["ref"] = "corsair-hx1000i-2025"
        r = variant("b02-am5-2x5090-x8x8", small)
        assert r["validity"]["status"] == "invalid"
        assert has(r["validity"]["reasons"], r"exceeds PSU continuous") and has(r["validity"]["reasons"], r"lacks connectors for GPU")
        assert has(R["b14-trx50-4x5090-invalid"]["validity"]["reasons"], r"exceeds PSU continuous 2200 W")

        def low_v(b):
            b["settings"]["input_voltage_v"] = 115
        assert has(variant("b05-wrx90-4x-pro6000-maxq", low_v)["validity"]["reasons"], r"no rating at 115 V")

        def eps(b):
            b["parts"]["psu"]["ref"] = "corsair-hx1000i-2025"
            b["settings"]["input_voltage_v"] = 115
        assert has(variant("b07-epyc-9555-8ch", eps)["validity"]["reasons"], r"needs 3 8-pin CPU/ATX12V cables, PSU ships 2")

    def spacing_and_fit():
        r = R["b14-trx50-4x5090-invalid"]
        assert r["validity"]["status"] == "invalid" and has(r["validity"]["reasons"], r"needs 3 slots of clearance")

        def swap(ref):
            def m(b):
                for g in b["parts"]["gpus"]:
                    g["ref"] = ref
            return m
        assert has(variant("b04-trx50-4x-pro6000-maxq", swap("nvidia-rtx-3090-fe"))["validity"]["reasons"], r"needs 3 slots of clearance")
        p = variant("b05-wrx90-4x-pro6000-maxq", swap("nvidia-rtx-pro-6000-blackwell-server"))
        assert p["validity"]["status"] == "invalid" and has(p["validity"]["reasons"], r"passively cooled")

        def small_case(b):
            b["parts"]["case"] = "corsair-icue-link-3500x"
        assert has(variant("b02-am5-2x5090-x8x8", small_case)["validity"]["reasons"], r"PSU length 200 mm exceeds case limit 180 mm")

    def named_unknowns():
        def no_case(b):
            b["parts"]["case"] = None
        r = variant("b01-am5-1x5090", no_case)
        assert r["validity"]["status"] == "conditional" and has(r["validity"]["unknowns"], r"case not selected")
        assert r["price"]["status"] == "partial" and r["price"]["total"] is None and has(r["price"]["missing"], r"^case: not selected")
        e = R["b06-epyc-9555-12ch"]["price"]
        assert e["total"] is None and has(e["missing"], r"H14SSL-N")
        b3 = R["b03-am5-2x3090-m2-shares-lanes"]["price"]
        assert has(b3["missing"], r"RTX 3090") and b3["known_subtotal"] > 0

    def prebuilt_once():
        p = R["b13-supermicro-4x-pro6000-server"]
        assert len(p["price"]["lines"]) == 1 and p["price"]["total"] == 131737.1
        assert p["derived"]["accelerator_memory"]["dedicated_vram_gb"] == 384

    return [
        ("enabling ProArt M.2_2 changes the second CPU slot from x8 to x4; Hero M.2_2 disables PCIEX16_2", m2_lane_steal),
        ("a chipset x4 slot never counts as CPU x16", chipset_slot),
        ("8-channel-wired SP5 board gives 2/3 the peak bandwidth of the 12-channel board with the same CPU", channels_8_vs_12),
        ("2DPC lowers MT/s (Gigabyte MZ33-AR1 and AM5)", two_dpc),
        ("a shared-memory SoC is not double counted", shared_memory),
        ("insufficient PSU wattage, input voltage or connectors fails", psu_fails),
        ("GPU too thick for slot spacing, passive in a tower, or PSU too long for the case fails", spacing_and_fit),
        ("unknown clearance and unknown price stay named", named_unknowns),
        ("a prebuilt is billed once (its GPUs are not priced again)", prebuilt_once),
    ]


def normalize(x):
    return json.loads(json.dumps(x))


def build_provenance(spec, result):
    """One entry per source a build cites: its own system facts, then each priced line's source."""
    seen = {}
    for f in (spec.get("system_facts") or {}).values():
        if f.get("source_uri"):
            n, d = seen.get(f["source_uri"], (0, ""))
            seen[f["source_uri"]] = (n + 1, max(d, f["checked_at"]))
    facts = dict(seen)
    for line in result["price"]["lines"]:
        if line["source_uri"] and line["source_uri"] not in seen:
            seen[line["source_uri"]] = (0, line["checked_at"])
    return [{"source_uri": u, "checked_at": d, "verification_status": "unverified",
             "notes": f"cited by {facts[u][0]} system fact(s)" if u in facts else f"price observation for a {next(x['item'] for x in result['price']['lines'] if x['source_uri'] == u)} line"}
            for u, (_, d) in seen.items()]


def main() -> int:
    write = "--write" in sys.argv[1:]
    failures = 0

    def check(name, fn):
        nonlocal failures
        try:
            fn()
            print(f"ok    {name}")
        except Exception as exc:  # report every failing check, then exit nonzero
            failures += 1
            print(f"FAIL  {name}\n      {type(exc).__name__}: {exc}")

    results = {}
    for bid, (path, doc) in BUILDS.items():
        try:
            results[bid] = normalize(evaluate(doc["spec"]))
        except KeyError as exc:
            failures += 1
            print(f"FAIL  {bid}: {exc}")
    if failures:
        return 1

    if write:
        for bid, (path, doc) in BUILDS.items():
            doc["spec"].update(results[bid])
            doc["provenance"] = build_provenance(doc["spec"], results[bid])
            path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    else:
        def stored_match():
            drifted = [bid for bid, (_, doc) in BUILDS.items()
                       if {k: doc["spec"].get(k) for k in GENERATED} != results[bid]
                       or doc["provenance"] != build_provenance(doc["spec"], results[bid])]
            assert not drifted, f"stored derived/validity/price/provenance drifted for {drifted}; run python scripts/check_builds.py --write"
        check("stored derived/validity/price/provenance blocks match recomputation", stored_match)

    for name, fn in fixtures(results):
        check(f"fixture: {name}", fn)

    print("\n| build | validity | peak DRAM GB/s | VRAM / unified GB | price |\n|---|---|---|---|---|")
    for bid, r in results.items():
        a, pr = r["derived"]["accelerator_memory"], r["price"]
        mem = f"{a['unified_pool_gb']} unified" if a["unified_pool_gb"] else f"{a['dedicated_vram_gb']}"
        bw = r["derived"]["memory"]["peak_bandwidth_gbs"]
        price = (f"partial (${pr['known_subtotal']:,} known; {len(pr['missing'])} unpriced)" if pr["status"] == "partial"
                 else f"{pr['status']} ${pr['total']:,}")
        print(f"| {bid} | {r['validity']['status']} | {'unknown' if bw is None else bw} | {mem} | {price} |")
    print(f"\n{failures} check(s) failed" if failures else "\nall checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
