#!/usr/bin/env python3
"""Indigo Meta — report settimanale del meta Pokémon TCG.

Uso:
  python run_weekly.py                 # ultima settimana ISO completa
  python run_weekly.py --week 45 --year 2026
  python run_weekly.py --min-players 64 --handle @indigo.meta

Output in output/<anno>-W<settimana>/: report.json, carousel.html, slide_XX.png, caption.txt
"""
from __future__ import annotations

import argparse
import re
import json
from pathlib import Path

from indigo_meta.limitless import Limitless
from indigo_meta.metrics import build_report, last_completed_week
from indigo_meta.render import build_view, build_deck, render_html, render_png
from indigo_meta.cards import resolve_decklist
from indigo_meta.caption import template_caption, polish_with_claude
from indigo_meta.telegram import send_preview

ROOT = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--year", type=int)
    ap.add_argument("--week", type=int)
    ap.add_argument("--min-players", type=int, default=32)
    ap.add_argument("--handle", default="@indigo.meta")
    ap.add_argument("--no-telegram", action="store_true")
    ap.add_argument("--no-deck", action="store_true", help="salta la slide con la lista della settimana")
    ap.add_argument("--spotlight", action="store_true", help="genera anche il post «Mazzo sotto la lente»")
    ap.add_argument("--spotlight-extra", type=int, default=2, help="quanti altri mazzi raccontare")
    a = ap.parse_args()

    y, w = last_completed_week()
    year, week = a.year or y, a.week or w
    out = ROOT / "output" / f"{year}-W{week:02d}"
    out.mkdir(parents=True, exist_ok=True)

    api = Limitless(ROOT / "cache")
    report = build_report(api, year, week, min_players=a.min_players)
    (out / "report.json").write_text(json.dumps(report.to_dict(), indent=1, ensure_ascii=False))
    print(f"Dati: {report.tournaments} tornei, {report.players} liste ({api.calls} chiamate API)")

    deck = None
    if not a.no_deck:
        lists = [w for w in report.winners if w.get("decklist")]
        if lists:
            featured = max(lists, key=lambda w: w["players"])   # vincitore del torneo più grande
            try:
                cards = resolve_decklist(featured["decklist"], ROOT / "cache")
                found = sum(1 for c in cards if c.local)
                print(f"Lista della settimana: {featured['deck']} — immagini trovate {found}/{len(cards)}")
                deck = build_deck(featured, cards)
            except Exception as e:  # la lista non deve mai bloccare il report
                print(f"  Lista della settimana saltata: {e}")

    view = build_view(report, handle=a.handle, deck=deck)
    html = render_html(view, out / "carousel.html")
    slides = render_png(html, out)
    print(f"Slide: {len(slides)} PNG in {out}")

    caption = polish_with_claude(template_caption(view))
    (out / "caption.txt").write_text(caption, encoding="utf-8")
    print("Caption salvata.")

    if not a.no_telegram:
        send_preview(slides, caption, publish_key=out.name)

    if a.spotlight and deck:
        # Mazzi già raccontati nelle ultime 4 settimane (data/lente_fatti.json): si saltano, anche nelle varianti
        # con lo stesso Pokémon principale (Dragapult → anche Dragapult Dudunsparce).
        done = recent_spotlights()
        fresh = lambda name: name.split()[0].lower() not in done
        n = 1
        if fresh(deck["name"]):
            render_spotlight(view, deck, ROOT / "output" / f"{year}-W{week:02d}-lente", a.handle, cards=cards,
                             why=f"Ha vinto il torneo più grande della settimana: <b>1° su {deck['players']} giocatori</b>.")
            n = 2
        else:
            print(f"  Mazzo sotto la lente: {deck['name']} già raccontato di recente, passo al successivo")
        ranked = sorted(report.decks, key=lambda d: d.top8_share, reverse=True)
        others = [d for d in ranked if d.name != deck["name"] and d.tier and d.best_list and fresh(d.name)]
        for d in others[:a.spotlight_extra + (2 - n)]:
            try:
                cards = resolve_decklist(d.best_list["decklist"], ROOT / "cache")
                dk = build_deck(d.best_list, cards)
                rank = ranked.index(d) + 1
                why = (f"Tier {d.tier}: <b>{d.top8} posti in top 8</b> questa settimana, "
                       f"{'il dato più alto' if rank == 1 else f'il {rank}° dato più alto'} del meta.")
                out_dir = ROOT / "output" / (f"{year}-W{week:02d}-lente" + ("" if n == 1 else str(n)))
                render_spotlight(view, dk, out_dir, a.handle, why=why, cards=cards)
                n += 1
            except Exception as e:
                print(f"  Spotlight {d.name} saltato: {e}")


def recent_spotlights(days: int = 28) -> set[str]:
    """Prima parola dei mazzi usciti come «Mazzo sotto la lente» negli ultimi `days` giorni."""
    import datetime as dt
    f = ROOT / "data" / "lente_fatti.json"
    if not f.exists():
        return set()
    today = dt.date.today()
    return {e["deck"].split()[0].lower() for e in json.loads(f.read_text(encoding="utf-8"))
            if (today - dt.date.fromisoformat(e["date"])).days <= days}


def render_spotlight(view: dict, deck: dict, out: Path, handle: str, why: str = "", cards: list | None = None) -> None:
    """Post «Mazzo sotto la lente»: numeri, carte chiave con il loro ruolo, piano di gioco, lista, chiusura.
    Senza analisi (né file a mano né Claude) esce nel formato corto: numeri + lista."""
    from indigo_meta.spotlight import analysis, render_post
    from indigo_meta.render import pct, pp
    r = view["r"]
    sp = next((d for d in r.decks if d.name == deck["name"]), None)
    if not sp:
        print("  Mazzo sotto la lente saltato: mazzo non trovato nei dati")
        return
    avg = view["avg_conv"]
    if sp.conversion >= avg * 1.2:
        verdict = "Converte <b>sopra la media</b>: porta risultati più di quanto si gioca. Da tenere d'occhio."
    elif sp.delta is not None and sp.delta >= 2:
        verdict = ("<b>In forte crescita</b>, ma converte ancora sotto la media: lo stanno provando in tanti. "
                   "I risultati arriveranno?")
    else:
        verdict = ("Numeri <b>nella media</b>: si gioca tanto e converte come gli altri. Un mazzo solido, "
                   "non ancora dominante.") if sp.conversion >= avg * 0.8 else (
                   "Converte <b>sotto la media</b>: arriva in top 8 meno spesso di quanto si gioca. Serve la lista giusta.")
    an = analysis(deck, cards or [], sp, avg) if cards else None
    cover = dict(
        kicker="Mazzo sotto la lente", title=sp.name, why=why, verdict=verdict, closing="",
        stats=[(pct(sp.share), "meta share"),
               (pp(sp.delta) if sp.delta is not None else "–", f"vs settimana {r.week - 1}"),
               (sp.top8, f"top 8 su {sp.entries} liste"),
               (pct(sp.conversion), f"conversion (media {pct(avg)})")],
        source=f"Dati: {r.tournaments} tornei online su Play Limitless (non i major) · {view['dates_it']}")
    slides = render_post(out, cover, deck, an, handle, f"SETTIMANA {r.week}")
    caption = "\n".join([
        f"🔎 MAZZO SOTTO LA LENTE · {sp.name}", "",
        re.sub(r"<[^>]+>", "", why), "",
        f"Lista: {deck['place']}° posto su {deck['players']} giocatori ({deck['tournament']}).", "",
        *([f"💶 Costo indicativo: {deck['price']}. È la somma dei prezzi «trend» di Cardmarket per le 60 carte singole "
           f"(dati TCGdex, {deck['price_date']}), spedizione esclusa: il prezzo reale cambia con versione, lingua e condizioni.", ""]
          if deck.get("price") else []),
        f"📊 Meta share: {pct(sp.share)}" + (f" ({pp(sp.delta)} vs settimana prima)" if sp.delta is not None else ""),
        f"🎯 Top 8: {sp.top8} su {sp.entries} liste · conversion {pct(sp.conversion)} (media {pct(avg)})", "",
        *([f"🃏 Le carte chiave: " + " · ".join(f"{k['name']} ({k['role'].lower()})" for pg in an["pages"] for k in pg), ""]
          if an else []),
        (f"Carte chiave, piano di gioco e lista completa nelle slide. Lo porteresti al prossimo torneo? 👇"
         if an else "Nella seconda slide la lista, carta per carta. Lo porteresti al prossimo torneo? 👇"), "",
        f"Da dove vengono i dati: {r.tournaments} tornei Standard online giocati su Play Limitless ({view['dates_it']}, "
        f"almeno {r.min_players} giocatori, {r.players} liste). Non sono i major dal vivo: lì il meta può essere diverso.", "",
        "Dati: Limitless TCG · immagini carte © Pokémon / Nintendo / Creatures / GAME FREAK", "",
        "#pokemontcg #pokemontcgitalia #ptcg #decklist #metagame #tcgitalia"])
    (out / "caption.txt").write_text(caption, encoding="utf-8")
    (out / "deck.txt").write_text(sp.name, encoding="utf-8")   # per ricordarlo in data/lente_fatti.json
    print(f"Mazzo sotto la lente: {len(slides)} slide in {out}")


if __name__ == "__main__":
    main()
