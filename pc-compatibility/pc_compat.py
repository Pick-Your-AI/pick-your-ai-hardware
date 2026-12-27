#!/usr/bin/env python3
"""Typed PC compatibility: normalize proposed part records and check part combinations.

This checker evaluates the proposed PC component fields. Contract changes go through research #40.
Standard library only, Python 3.11+.

Two layers:

* ``normalize(doc)`` turns a record in the shape of pick-your-ai-hardware PR #2
  (``catalog/proposed/<kind>/<id>.json``, facts as ``{"value": ...}``) into a
  ``compat`` block of canonical ids and numbers (compat-fields.vnext.schema.json).
  Vendor text that does not map to the vocabulary is never guessed: the field
  is null and listed in ``unresolved``.
* ``check(parts, ...)`` compares compat blocks: socket, cooler socket, memory
  generation / module form / ECC / slot count, board form factor and size
  against the case, CPU TDP against the board limit, and the power budget
  against the PSU rating at the input voltage. Result status is ``invalid``
  (a typed fact rules the combination out), ``conditional`` (nothing rules it
  out but a blocking unknown remains) or ``valid``.

CLI::

    python pc-compatibility/pc_compat.py check pc-compatibility/fixtures/illustrative/builds.json
    python pc-compatibility/pc_compat.py coverage <catalog/proposed dir>
    python pc-compatibility/pc_compat.py pair <catalog/proposed dir> <board-id> <module-id>
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VOCAB = json.loads((HERE / "vocab.json").read_text(encoding="utf-8"))

PLATFORM_ALLOWANCE_W = {"desktop": 75, "workstation": 150, "server": 150}  # same engineering allowance as PR #2
HEADROOM_MIN_PCT = 10
FIT_TOLERANCE_MM = 1
OPEN_SIZE_FORMS = {"e_atx", "nonstandard", "deep_micro_atx"}


def _key(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().casefold()


def _alias_index(table: dict, field: str = "aliases") -> dict[str, str]:
    idx = {}
    for cid, entry in table.items():
        for alias in entry[field]:
            k = _key(alias)
            if k in idx and idx[k] != cid:
                raise ValueError(f"alias {alias!r} maps to both {idx[k]} and {cid}")
            idx[k] = cid
    return idx


SOCKETS = _alias_index(VOCAB["sockets"])
BOARD_FORMS = _alias_index(VOCAB["board_form_factors"])
PSU_FORMS = _alias_index(VOCAB["psu_form_factors"])
GENERATIONS = _alias_index(VOCAB["memory_generations"])


# ---------- fact access ----------
def fv(fact):
    """Value of a PR #2 fact object, or a bare value."""
    if isinstance(fact, dict) and "value" in fact:
        return fact["value"]
    return fact


def _num(x):
    """Numbers only; integral floats become ints so derived text reads 2800 W, not 2800.0 W."""
    if not isinstance(x, (int, float)) or isinstance(x, bool):
        return None
    return int(x) if isinstance(x, float) and x.is_integer() else x


def _radiator_mm(fact, size):
    """One radiator size of a fact in mm. None for any other unit, or for a size that is not a finite number above 0. Bare numbers are mm."""
    size = _num(size)
    in_mm = not isinstance(fact, dict) or fact.get("unit", "mm") == "mm"
    return size if in_mm and size is not None and 0 < size < math.inf else None


class _Out:
    def __init__(self, kind, item_ref):
        self.doc = {"kind": kind, "item_ref": item_ref, "compat": {}, "unresolved": [], "warnings": []}

    def miss(self, field, raw, reason):
        self.doc["unresolved"].append({"field": field, "raw": raw, "reason": reason})
        return None


# ---------- vocabulary parsing ----------
def socket_id(raw, out: _Out | None = None, field="socket"):
    if raw is None:
        return out.miss(field, raw, "not stated") if out else None
    cid = SOCKETS.get(_key(raw))
    if cid is None and out:
        out.miss(field, raw, "label not in vocab.json sockets")
    return cid


def board_form_id(raw, out: _Out | None = None):
    if raw is None:
        return out.miss("form_factor", raw, "not stated") if out else None
    cid = BOARD_FORMS.get(_key(raw))
    if cid is None and out:
        out.miss("form_factor", raw, "label not in vocab.json board_form_factors")
    return cid


_GEN_RE = re.compile(r"(?<![A-Za-z])(LP)?DDR(\d)(X)?(?![A-Za-z0-9])", re.I)


def generations(text) -> list[str]:
    """DRAM generations named in vendor text, e.g. 'DDR5(6400MT/s), MRDIMM(8800MT/s)' -> ['ddr5']."""
    if text is None:
        return []
    found = []
    for m in _GEN_RE.finditer(str(text)):
        cid = GENERATIONS.get(_key(m.group(0)))
        if cid and cid not in found:
            found.append(cid)
    if not found:
        cid = GENERATIONS.get(_key(text))
        if cid:
            found.append(cid)
    return found


# Order matters: longer, more specific forms are matched and removed before the generic ones,
# so 'MRDIMM' or '3DS RDIMM' never also count as a plain RDIMM.
_FORM_PATTERNS = [
    ("rdimm_3ds", r"3DS[\s-]*RDIMM|RDIMM[\s-]*3DS"),
    ("mrdimm", r"MRDIMM"),
    ("lrdimm", r"LRDIMM"),
    ("nvdimm", r"NVDIMM"),
    ("cudimm", r"CUDIMM"),
    ("sodimm", r"SO-?DIMM"),
    ("on_package", r"on-package|unified memory"),
    ("rdimm", r"RDIMM|Registered"),
    ("udimm", r"UDIMM|unbuffered"),
]


def module_forms(text) -> list[str]:
    if text is None:
        return []
    rest, found = str(text), []
    for cid, pat in _FORM_PATTERNS:
        rx = re.compile(pat, re.I)
        if rx.search(rest):
            found.append(cid)
            rest = rx.sub(" ", rest)
    return found


def board_ecc(raw, forms) -> str | None:
    """Board ECC support from PR #2 text or boolean."""
    if raw is True:
        return "required" if forms and all(f in ("rdimm", "rdimm_3ds", "lrdimm", "mrdimm", "nvdimm") for f in forms) else "supported"
    if raw is False:
        return "unsupported"
    if not isinstance(raw, str):
        return None
    t = raw.casefold()
    if "non-ecc mode" in t:
        return "inactive"
    if re.search(r"non-ecc[^,;]*\bonly\b", t) or re.search(r"non-ecc[^,;]*listed only", t):
        return "unsupported"
    if "ecc" in t:
        return "supported"
    return None


def cpu_ecc(raw) -> bool | None:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        t = raw.strip().casefold()
        if t.startswith("yes"):
            return True
        if t.startswith("no"):
            return False
    return None


# ---------- normalization per kind ----------
def normalize(doc: dict) -> dict:
    kind, spec = doc["kind"], doc["spec"]
    out = _Out(kind, doc["id"])
    c = out.doc["compat"]
    if kind == "cpu":
        sock = fv(spec.get("socket"))
        c["socket"] = socket_id(sock, out)
        mt, sub = fv(spec.get("memory_type")), fv(spec.get("memory_subtype"))
        gens = generations(mt)
        if not gens:
            out.miss("memory.generations", mt, "no DRAM generation in memory_type")
        c["memory"] = {
            "generations": gens,
            # Only memory_subtype states module forms as a list. memory_type text such as
            # 'DDR5(6400MT/s), MRDIMM(8800MT/s)' names a speed exception, not the full form list,
            # so it is not used: an empty list means "CPU vendor does not say", and the board decides.
            "module_forms": module_forms(sub) if sub else [],
            "ecc": cpu_ecc(fv(spec.get("ecc"))),
            "channels": _num(fv(spec.get("memory_channels"))),
        }
        if c["memory"]["ecc"] is None:
            out.miss("memory.ecc", fv(spec.get("ecc")), "ECC support not stated")
        c["power"] = {"tdp_w": _num(fv(spec.get("tdp"))), "ppt_w": _num(fv(spec.get("ppt")))}
        if c["power"]["tdp_w"] is None:
            out.miss("power.tdp_w", fv(spec.get("tdp")), "TDP not stated")
        if c["power"]["ppt_w"] is None:
            out.miss("power.ppt_w", fv(spec.get("ppt")), "package power limit not published; budgets fall back to TDP")
    elif kind == "motherboard":
        c["socket"] = socket_id(fv(spec.get("socket")), out)
        c["socket_count"] = _num(fv(spec.get("sockets_count")))
        c["form_factor"] = board_form_id(fv(spec.get("form_factor")), out)
        dims = fv(spec.get("dimensions_mm"))
        c["board_mm"] = {"w": dims["w"], "d": dims["d"]} if isinstance(dims, dict) and _num(dims.get("w")) and _num(dims.get("d")) else out.miss("board_mm", dims, "dimensions not stated")
        mem = spec.get("memory") or {}
        mtype = fv(mem.get("type"))
        forms = module_forms(mtype)
        gens = generations(mtype)
        if not gens:
            out.miss("memory.generations", mtype, "no DRAM generation in memory.type")
        if not forms:
            out.miss("memory.module_forms", mtype, "no module form in memory.type")
        if mtype and "bypass" in str(mtype).casefold():
            out.doc["warnings"].append(f"memory.type qualifies CUDIMM support: {mtype!r}")
        ecc_raw = fv(mem.get("ecc"))
        ecc = board_ecc(ecc_raw, forms)
        if ecc is None:
            out.miss("memory.ecc", ecc_raw, "ECC support not stated or not parseable")
        c["memory"] = {
            "generations": gens,
            "module_forms": forms,
            "ecc": ecc,
            "slots": _num(fv(mem.get("dimm_slots"))),
            "channels_per_socket": _num(fv(mem.get("channels_per_socket"))),
            "dimms_per_channel_max": _num(fv(mem.get("dimms_per_channel"))),
        }
        c["power"] = {"cpu_tdp_max_w": _num(fv(spec.get("cpu_tdp_max")))}
    elif kind == "memory_module":
        gen = generations(fv(spec.get("ddr")))
        forms = module_forms(fv(spec.get("module_type")))
        c["generation"] = gen[0] if len(gen) == 1 else out.miss("generation", fv(spec.get("ddr")), "not exactly one DRAM generation")
        c["module_form"] = forms[0] if len(forms) == 1 else out.miss("module_form", fv(spec.get("module_type")), "not exactly one module form")
        ecc = fv(spec.get("ecc"))
        c["ecc"] = ecc if isinstance(ecc, bool) else out.miss("ecc", ecc, "not stated")
        c["capacity_gb"] = _num(fv(spec.get("capacity_gb")))
        c["ranks"] = _num(fv(spec.get("ranks")))
        c["rated_mts"] = _num(fv(spec.get("rated_mts")))
    elif kind == "cooler":
        socks = []
        for raw in fv(spec.get("sockets")) or []:
            cid = socket_id(raw, out, "sockets")
            if cid and cid not in socks:
                socks.append(cid)
        c["sockets"] = socks
        ct = fv(spec.get("cooler_type"))
        c["cooler_type"] = ct if ct in ("air", "aio") else out.miss("cooler_type", ct, "not air or aio")
        c["height_mm"] = _num(fv(spec.get("height_mm")))
        if c["height_mm"] is None and c["cooler_type"] == "air":
            out.miss("height_mm", fv(spec.get("height_mm")), "not stated")
        rad = spec.get("radiator_mm")
        c["radiator_mm"] = _radiator_mm(rad, fv(rad))
        if c["radiator_mm"] is None and c["cooler_type"] == "aio":
            out.miss("radiator_mm", rad, "missing, malformed or not in mm")
    elif kind == "chassis":
        forms = []
        for raw in fv(spec.get("board_form_factors")) or []:
            cid = board_form_id(raw, out)
            if cid and cid not in forms:
                forms.append(cid)
        if spec.get("board_form_factors") is None:
            out.miss("board_form_factors", None, "no supported board form factor list in the record (proposed field)")
        c["board_form_factors"] = forms
        mb = fv(spec.get("max_board_mm"))
        c["max_board_mm"] = {"w": mb["w"], "d": mb["d"]} if isinstance(mb, dict) else out.miss("max_board_mm", mb, "not stated")
        c["max_gpu_length_mm"] = _num(fv(spec.get("max_gpu_length_mm")))
        if c["max_gpu_length_mm"] is None:
            out.miss("max_gpu_length_mm", fv(spec.get("max_gpu_length_mm")), "not stated")
        c["max_psu_length_mm"] = _num(fv(spec.get("max_psu_length_mm")))
        if c["max_psu_length_mm"] is None:
            out.miss("max_psu_length_mm", fv(spec.get("max_psu_length_mm")), "not stated")
        c["max_cooler_height_mm"] = _num(fv(spec.get("max_cooler_height_mm")))
        if c["max_cooler_height_mm"] is None:
            out.miss("max_cooler_height_mm", fv(spec.get("max_cooler_height_mm")), "not stated")
        top = spec.get("top_radiator_mm")
        tops = [_radiator_mm(top, x) for x in fv(top)] if isinstance(fv(top), list) else []
        c["top_radiator_mm"] = sorted(set(tops)) if tops and None not in tops else out.miss("top_radiator_mm", top, "missing, malformed or not in mm")
        if isinstance(top, dict) and top.get("basis") == "inferred":
            out.doc["warnings"].append("top_radiator_mm is inferred; the case vendor may not list every size")
        pforms = [PSU_FORMS[_key(x)] for x in fv(spec.get("psu_form_factors")) or [] if _key(x) in PSU_FORMS]
        if spec.get("psu_form_factors") is None:
            out.miss("psu_form_factors", None, "no supported PSU form factor list in the record (proposed field)")
        c["psu_form_factors"] = pforms
    elif kind == "psu":
        ff = fv(spec.get("form_factor"))
        c["form_factor"] = PSU_FORMS.get(_key(ff)) if ff else out.miss("form_factor", fv(spec.get("atx_version")), "physical PSU form factor not a field (atx_version is the power-delivery revision)")
        rows = fv(spec.get("continuous_w")) or []
        c["continuous_w"] = [{"input_v_min": r["input_v_min"], "input_v_max": r["input_v_max"], "watts": r["watts"]} for r in rows]
        if not rows:
            out.miss("continuous_w", None, "no continuous rating")
        c["length_mm"] = _num(fv(spec.get("length_mm")))
        if c["length_mm"] is None:
            out.miss("length_mm", fv(spec.get("length_mm")), "not stated")
    elif kind == "gpu":
        c["accelerator_ref"] = spec.get("accelerator_ref")
        if c["accelerator_ref"] is None:
            out.miss("accelerator_ref", None, "no link to a contracts/v1 accelerator item (see accelerator-crosswalk.json)")
        c["board_power_w"] = _num(fv(spec.get("board_power_w")))
        c["required_system_power_w"] = _num(fv(spec.get("required_system_power_w")))
        c["length_mm"] = _num(fv(spec.get("length_mm")))
        if c["length_mm"] is None:
            out.miss("length_mm", fv(spec.get("length_mm")), "not stated")
    else:
        raise ValueError(f"no compat block defined for kind {kind!r}")
    return out.doc


# ---------- checks ----------
def check(parts: dict, settings: dict | None = None) -> dict:
    """Check compat blocks. parts: cpu, board, memory {module, count}, cooler, case, psu {item, count}, gpus [..], cpu_count."""
    settings = settings or {}
    reasons, unknowns, warnings = [], [], []

    def unknown(name, blocks=True):
        unknowns.append({"name": name, "blocks": blocks})

    cpu, board = parts.get("cpu"), parts.get("board")
    cpu_count = parts.get("cpu_count", 1)
    if not cpu or not board:
        raise ValueError("cpu and board compat blocks are required")
    cc, bc = cpu["compat"], board["compat"]

    # socket
    cs, bs = cc.get("socket"), bc.get("socket")
    if cs is None or bs is None:
        unknown(f"socket not resolved (cpu {cs}, board {bs})")
    elif VOCAB["sockets"][cs]["mount"] == "soldered":
        reasons.append(f"CPU socket {cs} is soldered, not a part a board accepts")
    elif cs != bs:
        reasons.append(f"socket mismatch: CPU {cs} vs board {bs}")
    sc = bc.get("socket_count") or 1
    if cpu_count > sc:
        reasons.append(f"{cpu_count} CPUs on a {sc}-socket board")

    # TDP
    tdp, tdp_max = cc["power"].get("tdp_w"), bc["power"].get("cpu_tdp_max_w")
    if tdp is not None and tdp_max is not None and tdp > tdp_max:
        reasons.append(f"CPU TDP {tdp} W exceeds board limit {tdp_max} W")
    elif tdp_max is None:
        unknown("board CPU TDP limit not stated", blocks=False)

    # memory
    mem = parts.get("memory")
    if mem:
        mc, n = mem["module"]["compat"], mem["count"]
        bm, cm = bc["memory"], cc["memory"]
        gen, form = mc.get("generation"), mc.get("module_form")
        if gen is None:
            unknown("memory module generation not resolved")
        else:
            if not bm["generations"]:
                unknown("board memory generation not resolved")
            elif gen not in bm["generations"]:
                reasons.append(f"{gen} module on a board that takes {'/'.join(bm['generations'])}")
            if cm["generations"] and gen not in cm["generations"]:
                reasons.append(f"{gen} module with a CPU that takes {'/'.join(cm['generations'])}")
            elif not cm["generations"]:
                unknown("CPU memory generation not resolved", blocks=False)
        if form is None:
            unknown("memory module form not resolved")
        else:
            if not bm["module_forms"]:
                unknown("board module forms not resolved")
            elif form not in bm["module_forms"]:
                reasons.append(f"{form} module on a board that lists {'/'.join(bm['module_forms'])}")
            if cm["module_forms"] and form not in cm["module_forms"]:
                reasons.append(f"{form} module with a CPU that lists {'/'.join(cm['module_forms'])}")
        ecc = mc.get("ecc")
        if ecc is True and bm["ecc"] == "unsupported":
            reasons.append("ECC module on a board that lists non-ECC modules only")
        elif ecc is True and bm["ecc"] == "inactive":
            warnings.append("board accepts ECC modules but runs them without ECC")
        elif ecc is False and bm["ecc"] == "required":
            reasons.append("non-ECC module on a board that takes registered ECC memory only")
        elif ecc is True and cc["memory"].get("ecc") is False:
            warnings.append("CPU does not support ECC; ECC will be inactive")
        elif ecc is True and bm["ecc"] is None:
            unknown("board ECC support not stated", blocks=False)
        slots = bm.get("slots")
        if slots is not None and n > slots:
            reasons.append(f"{n} modules exceed {slots} DIMM slots")

    # cooler
    cooler = parts.get("cooler")
    if cooler:
        supported = cooler["compat"]["sockets"]
        if cs and cs not in supported:
            if not supported or any(u["field"] == "sockets" for u in cooler.get("unresolved", [])):
                unknown(f"cooler socket support not resolved for {cs}")
            else:
                reasons.append(f"cooler does not list socket {cs}")
    elif cs and VOCAB["sockets"][cs]["mount"] == "socketed":
        unknown("CPU cooler not selected")

    # case and form factor
    case, psu = parts.get("case"), parts.get("psu")
    gpus = parts.get("gpus", [])
    if case:
        kc = case["compat"]
        ff, dims, mx = bc.get("form_factor"), bc.get("board_mm"), kc.get("max_board_mm")
        if ff == "proprietary":
            reasons.append("proprietary server board: not a desktop case fit")
        if kc["board_form_factors"] and ff and ff not in kc["board_form_factors"] and ff not in OPEN_SIZE_FORMS:
            reasons.append(f"case does not list board form factor {ff}")
        if dims and mx:
            if dims["w"] > mx["w"] + FIT_TOLERANCE_MM or dims["d"] > mx["d"] + FIT_TOLERANCE_MM:
                reasons.append(f"board {dims['w']} x {dims['d']} mm exceeds case limit {mx['w']} x {mx['d']} mm")
            elif ff in OPEN_SIZE_FORMS:
                warnings.append(f"{ff} board fits by size; mounting-hole pattern is not modelled")
        elif not (kc["board_form_factors"] and ff):
            unknown("board size or case board limit not stated")
        # A missing measurement or limit is a blocking unknown, never a silent pass.
        gmax = kc.get("max_gpu_length_mm")
        for g in gpus:
            gl = g["compat"].get("length_mm")
            if gl is None or gmax is None:
                unknown(f"GPU {g['item_ref']} length or case GPU length limit not stated")
            elif gl > gmax:
                reasons.append(f"GPU {g['item_ref']} {gl} mm exceeds case limit {gmax} mm")
        if psu:
            pl, pmax = psu["item"]["compat"].get("length_mm"), kc.get("max_psu_length_mm")
            if pl is None or pmax is None:
                unknown("PSU length or case PSU length limit not stated")
            elif pl > pmax:
                reasons.append(f"PSU {pl} mm exceeds case limit {pmax} mm")
        pf = psu["item"]["compat"].get("form_factor") if psu else None
        if psu and kc["psu_form_factors"] and pf and pf not in kc["psu_form_factors"]:
            reasons.append(f"case does not take a {pf} PSU")
        elif psu and (not kc["psu_form_factors"] or pf is None):
            unknown("PSU form factor or case PSU form factors not stated", blocks=False)
        if cooler and cooler["compat"]["cooler_type"] == "air":
            h, hmax = cooler["compat"].get("height_mm"), kc.get("max_cooler_height_mm")
            if h is None or hmax is None:
                unknown("air cooler height or case cooler height limit not stated")
            elif h > hmax:
                reasons.append(f"cooler {h} mm exceeds case limit {hmax} mm")
        elif cooler and cooler["compat"]["cooler_type"] == "aio":
            # Only the top mount is modelled; front and side mounts are not fields yet.
            r, tops = cooler["compat"].get("radiator_mm"), kc.get("top_radiator_mm")
            if r is None or not tops:
                unknown("AIO radiator size or case top radiator sizes not resolved")
            elif r not in tops:
                unknown(f"radiator ({r} mm) does not fit the case top mount; front and side mounts not modelled")
            else:
                warnings += [w for w in case.get("warnings", []) if w.startswith("top_radiator_mm")]
        elif cooler:
            unknown("cooler type not resolved: case cooler fit not checked")
    else:
        unknown("case not selected")

    # power
    power = None
    if psu:
        volts = settings.get("input_voltage_v", 115)
        cls = settings.get("class", "desktop")
        rows = psu["item"]["compat"]["continuous_w"]
        row = next((r for r in rows if r["input_v_min"] <= volts <= r["input_v_max"]), None)
        psu_w = row["watts"] * psu.get("count", 1) if row else 0
        if not row:
            reasons.append(f"PSU has no rating at {volts} V input")
        gpu_w = 0
        for g in gpus:
            w = g["compat"].get("board_power_w")
            if w is None:
                unknown(f"GPU {g['item_ref']} board power not stated")
            else:
                gpu_w += w
        ppt = cc["power"].get("ppt_w")
        per_cpu = ppt if ppt is not None else tdp
        if per_cpu is None:
            unknown("CPU power not stated")
            per_cpu = 0
        elif ppt is None:
            warnings.append("CPU power budget uses TDP; package power limit not published")
        demand = gpu_w + per_cpu * cpu_count + PLATFORM_ALLOWANCE_W[cls]
        power = {"demand_w": demand, "gpu_w": gpu_w, "cpu_w": per_cpu * cpu_count, "platform_allowance_w": PLATFORM_ALLOWANCE_W[cls], "psu_w": psu_w, "input_voltage_v": volts}
        if len(gpus) == 1:
            floor = gpus[0]["compat"].get("required_system_power_w")
            if floor is not None and psu_w and psu_w < floor:
                reasons.append(f"GPU vendor requires a {floor} W system PSU, PSU gives {psu_w} W")
        if psu_w and demand > psu_w:
            reasons.append(f"power demand {demand} W exceeds PSU {psu_w} W at {volts} V")
        elif psu_w:
            pct = round(100 * (psu_w - demand) / psu_w, 2)
            power["headroom_pct"] = pct
            if pct < HEADROOM_MIN_PCT:
                unknown(f"power headroom {pct}% under {HEADROOM_MIN_PCT}%")
    else:
        unknown("PSU not selected")

    status = "invalid" if reasons else "conditional" if any(u["blocks"] for u in unknowns) else "valid"
    return {"status": status, "reasons": reasons, "unknowns": unknowns, "warnings": warnings, "power": power}


# ---------- loading ----------
def load_catalog(root: Path) -> dict[str, dict]:
    reg = {}
    for path in sorted(Path(root).glob("*/*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("kind") in ("cpu", "motherboard", "memory_module", "cooler", "chassis", "psu", "gpu"):
            reg[doc["id"]] = doc
    return reg


def resolve_build(build: dict, items: dict[str, dict]) -> tuple[dict, dict]:
    """Turn a build of item ids into a parts dict of compat blocks."""
    def n(ref):
        return normalize(items[ref])
    p = build["parts"]
    parts = {"cpu": n(p["cpu"]), "board": n(p["board"]), "cpu_count": p.get("cpu_count", 1)}
    if "memory" in p:
        parts["memory"] = {"module": n(p["memory"]["module"]), "count": p["memory"]["count"]}
    for k in ("cooler", "case"):
        if p.get(k):
            parts[k] = n(p[k])
    if p.get("psu"):
        parts["psu"] = {"item": n(p["psu"]["ref"]), "count": p["psu"].get("count", 1)}
    parts["gpus"] = [n(g) for g in p.get("gpus", [])]
    return parts, build.get("settings", {})


def coverage(items: dict[str, dict]) -> dict:
    """Per kind: records, records with nothing unresolved, and unresolved counts per field."""
    out = {}
    for doc in items.values():
        nd = normalize(doc)
        k = out.setdefault(doc["kind"], {"records": 0, "fully_resolved": 0, "unresolved": {}, "unmapped_labels": {}})
        k["records"] += 1
        if not nd["unresolved"]:
            k["fully_resolved"] += 1
        for u in nd["unresolved"]:
            k["unresolved"][u["field"]] = k["unresolved"].get(u["field"], 0) + 1
            if "not in vocab" in u["reason"]:
                k["unmapped_labels"][str(u["raw"])] = k["unmapped_labels"].get(str(u["raw"]), 0) + 1
    return dict(sorted(out.items()))


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("check", "coverage", "pair"):
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "check":
        data = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        items = {d["id"]: d for d in data["items"]}
        failed = 0
        for b in data["builds"]:
            parts, settings = resolve_build(b, items)
            r = check(parts, settings)
            ok = r["status"] == b.get("expect") and (
                "expect_reason" not in b or any(b["expect_reason"] in x for x in r["reasons"]))
            failed += not ok
            print(f"{'ok  ' if ok else 'FAIL'} {b['id']}: {r['status']} (expected {b.get('expect')})")
            for line in r["reasons"]:
                print(f"       reason: {line}")
        return 1 if failed else 0
    items = load_catalog(Path(argv[1]))
    if cmd == "coverage":
        print(json.dumps(coverage(items), indent=2))
        return 0
    a, b = normalize(items[argv[2]]), normalize(items[argv[3]])
    print(json.dumps({"a": a, "b": b}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
