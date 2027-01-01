#!/usr/bin/env python3
"""The adopted Weeklies top-10 rule (sector cap ≤2), computed for
printing on the Monday board PDF.

Approved for the PDF by Josh 2026-12-23 (the rule itself was adopted
2026-12-22; adoption record:
files/weeklies-top10-sector-cap-adoption-2026-12-22.md). DISPLAY
ONLY: this module reads the already-ordered board picks and reports
which 10 the rule selects. It never changes board generation,
caching, ordering, or any scoring — the rule shadow
(hidden_files/weeklies-top10-rule-shadow/) keeps scoring the capped
arm forward exactly as registered, from the 2026-12-28 board.

THE RULE (frozen, verbatim from the adoption record): walk the board
in board order; skip a pick if its contract costs more than $2,000
(recorded entry ask above $10.00) or if its sector already has 2
accepted picks; the first 10 accepted picks form the list; $10,000
split evenly — $1,000 per pick. Sectors are board_flags.SECTORS
("Index ETF" is a capped bucket like any other).

The selection logic is NOT re-implemented here: the walk is imported
from the rule shadow's own scorer (score_top10_rule.walk, with the
arm's cap taken from its ARMS table), and the sector map comes from
board_flags — the same two sources the scorer uses — so the printed
list is the capped_sector2 arm's walk by construction. The scorer's
universe discipline is mirrored: only picks with a recorded entry ask
(present, non-zero) enter the walk; a pick with no recorded ask
cannot be priced against the $2,000 test and is never selected.

Stdlib only. CLI for verification:
    capped_top10.py <board.json>
prints the selected list, one pick per line.
"""
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCORER_PATH = (HERE.parent / "weeklies-top10-rule-shadow" /
               "score_top10_rule.py")
ARM = "capped_sector2"
ALLOCATION = 1000.0  # $10,000 split evenly across the 10 picks


def _load_scorer():
    """Import the rule shadow's scorer module (its walk + sector
    map), the way that scorer itself imports board_flags. Raises if
    the scorer is missing/unreadable — the PDF generator isolates
    that failure and renders the board without this section."""
    sys.dont_write_bytecode = True  # never leave __pycache__ in its tree
    try:
        spec = importlib.util.spec_from_file_location(
            "weeklies_top10_rule_shadow", SCORER_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.dont_write_bytecode = False


def capped_selection(ordered_picks):
    """The capped top-10 selection for a board.

    `ordered_picks` must already be in board order (the caller's
    ranking is untouched and never mutated). Returns a dict:
      {"selected": [ {rank, ticker, sector, dir, strike, exp, ask,
                      contract_price, allocation}, ... ],
       "unpriced": <picks with no recorded ask, never selectable>,
       "cap": <the arm's sector cap>}
    `rank` is the pick's 1-based position on the full board.
    """
    scorer = _load_scorer()
    cap = scorer.ARMS[ARM]
    rows = []
    unpriced = 0
    for i, p in enumerate(ordered_picks, start=1):
        ask = p.get("ask")
        if ask is None or ask == 0:
            unpriced += 1
            continue
        rows.append({"ticker": str(p.get("t") or ""),
                     "dir": p.get("dir"),
                     "entry_ask": float(ask),
                     "_rank": i, "_pick": p})
    selected_rows, _cap_skips = scorer.walk(rows, cap["sector_cap"],
                                            cap["price_cap"])
    selected = []
    for r in selected_rows:
        p = r["_pick"]
        ask = float(p["ask"])
        selected.append({
            "rank": r["_rank"],
            "ticker": r["ticker"],
            "sector": scorer.sector_of(r["ticker"]),
            "dir": p.get("dir"),
            "strike": p.get("strike"),
            "exp": p.get("exp"),
            "ask": ask,
            "contract_price": ask * 100.0,
            "allocation": ALLOCATION,
        })
    return {"selected": selected, "unpriced": unpriced, "cap": cap}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    board = json.loads(Path(sys.argv[1]).read_text())
    sys.path.insert(0, str(HERE))
    import board_flags  # the generator's own board-order key
    picks = sorted(board.get("picks", []), key=board_flags._rank_key)
    result = capped_selection(picks)
    for s in result["selected"]:
        print(f"#{s['rank']:>2} {s['ticker']:<6} {s['sector']:<16} "
              f"{s['dir']} {s['strike']} exp {s['exp']} "
              f"ask {s['ask']:.2f} contract ${s['contract_price']:,.0f} "
              f"alloc ${s['allocation']:,.0f}")
    print(f"({len(result['selected'])} selected, cap "
          f"{result['cap']}/sector, {result['unpriced']} unpriced)")
