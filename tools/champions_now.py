#!/usr/bin/env python3
"""Rifà «I mazzi dei campioni» di un major (anche con un titolo di copertina scelto a mano), lo mette su _site/<key>,
lo sposta in coda all'orario indicato; con --preview (dopo il deploy del sito) manda l'anteprima Telegram con «Pubblica».

  python tools/champions_now.py --tid 586 --key campioni-stuttgart --headline "Slowking vince il Regional di Stoccarda" --at 18:30
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import run_watch as W  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tid", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--headline", default="")
    ap.add_argument("--at", default="", help="HH:MM di oggi (ora italiana); vuoto = lascia l'orario in coda")
    ap.add_argument("--preview", action="store_true", help="solo l'anteprima Telegram (dopo che il sito è online)")
    a = ap.parse_args()
    if a.preview:
        from indigo_meta.telegram import send_preview
        dst = ROOT / "_site" / a.key
        head = (f"In coda per oggi alle {a.at}; se vuoi farlo uscire subito, premi Pubblica.\n\n" if a.at else "")
        send_preview(sorted(dst.glob("slide_*.jpg")), head + (dst / "caption.txt").read_text(), a.key)
        return
    ids = json.loads(W.IDS.read_text())
    cc = next((e.get("cc", "") for e in ids if str(e["tid"]) == a.tid), "")
    W.run("run_champions.py", "--tid", a.tid, "--cc", cc, *(["--headline", a.headline] if a.headline else []))
    src = ROOT / "output" / f"campioni-{a.tid}"
    slides = W.to_site(src, a.key)
    queue = W.load_json(W.QUEUE, [])
    if a.at:
        h, m = (int(x) for x in a.at.split(":"))
        when = dt.datetime.now(W.TZ).replace(hour=h, minute=m, second=0, microsecond=0)
        queue = [q for q in queue if q["key"] != a.key]
        W.put(queue, a.key, when, "campioni del major")
        W.QUEUE.write_text(json.dumps(queue, ensure_ascii=False, indent=1))
    print(f"Pronto: {a.key}, {len(slides)} slide")


if __name__ == "__main__":
    main()
