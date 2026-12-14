#!/usr/bin/env python3
"""render.py — show-ops dashboard: patchplan-JSON → zelfstandige dashboard.html.

Leest de patchplan-output van `showtools.py patch` en rendert die als een
leesbaar dashboard in een redactionele stijl (papier/inkt-palet, display-serif,
tokens --kleur-* / --stap-* / --ruimte-*).

Per universe:
  * overzicht  — fixture | mode | footprint | startadres–eindadres
  * bezetting  — gebruikte kanalen / 512 (+ percentage)
  * visuele balk — 512 kanalen breed, fixtures als segmenten, gaten zichtbaar
  * overlapwaarschuwingen wanneer adresruimtes botsen

Alleen Python-stdlib (geen dependencies). De HTML is volledig zelfstandig:
alle stijl (incl. de tokens) staat inline, geen CDN, geen externe
assets. Werkt dus offline en als losse bijlage.

Gebruik:
  render.py <plan.json> [-o dashboard.html] [--title "Hall A"]
  render.py <plan.json>                 # schrijft dashboard.html ernaast
"""
from __future__ import annotations

import argparse
import datetime as _dt
import html
import json
import sys
from pathlib import Path

DMX_SIZE = 512

# Segmentkleuren voor fixtures in de balk — bewust binnen het editoriale palet
# (accent/vlek + neutrale inkttinten), cyclisch per fixture-index. Geen neon.
SEGMENT_KLEUREN = [
    "var(--kleur-accent)",
    "var(--kleur-vlek)",
    "var(--kleur-accent-diep)",
    "color-mix(in srgb, var(--kleur-vlek) 65%, var(--kleur-inkt))",
    "color-mix(in srgb, var(--kleur-accent) 55%, var(--kleur-inkt))",
    "color-mix(in srgb, var(--kleur-vlek) 45%, var(--kleur-papier))",
]


# --------------------------------------------------------------------------- #
# Analyse van het plan (zelfstandig — de footprint zit al in de plan-entries,
# dus we hebben de OFL-dataset hier niet nodig)
# --------------------------------------------------------------------------- #
def _entry_span(e: dict) -> tuple[int, int]:
    start = int(e["address"])
    return start, start + int(e["footprint"]) - 1


def _overlaps(entries: list[dict]) -> list[tuple[str, str]]:
    spans = sorted(
        (_entry_span(e) + (e.get("label", e.get("fixture", "?")),) for e in entries),
        key=lambda t: t[0],
    )
    out: list[tuple[str, str]] = []
    for i, (s1, e1, l1) in enumerate(spans):
        for s2, e2, l2 in spans[i + 1:]:
            if s2 <= e1:
                out.append((l1, l2))
    return out


def _segments(entries: list[dict]) -> list[dict]:
    """Balksegmenten over 512 kanalen: fixtures + expliciete gaten, op adres."""
    ordered = sorted(entries, key=lambda e: int(e["address"]))
    segs: list[dict] = []
    cursor = 1
    kleur_index = 0
    for e in ordered:
        start, end = _entry_span(e)
        if start > cursor:  # vrij gat vóór deze fixture
            segs.append({"soort": "gat", "start": cursor, "eind": start - 1,
                         "kanalen": start - cursor})
        segs.append({
            "soort": "fixture",
            "start": start,
            "eind": end,
            "kanalen": end - start + 1,
            "label": e.get("label", e.get("fixture", "?")),
            "fixture": e.get("fixture", "?"),
            "mode": e.get("mode", "?"),
            "kleur": SEGMENT_KLEUREN[kleur_index % len(SEGMENT_KLEUREN)],
        })
        kleur_index += 1
        cursor = max(cursor, end + 1)
    if cursor <= DMX_SIZE:  # resterende vrije ruimte tot 512
        segs.append({"soort": "gat", "start": cursor, "eind": DMX_SIZE,
                     "kanalen": DMX_SIZE - cursor + 1})
    return segs


def analyse(plan: dict) -> dict:
    universes = []
    total_fixtures = 0
    total_used = 0
    for uni_id in sorted(plan.get("universes", {}), key=lambda k: int(k)):
        entries = plan["universes"][uni_id]
        used = sum(int(e["footprint"]) for e in entries)
        total_fixtures += len(entries)
        total_used += used
        universes.append({
            "id": uni_id,
            "entries": sorted(entries, key=lambda e: int(e["address"])),
            "used": used,
            "vrij": DMX_SIZE - used,
            "pct": round(used / DMX_SIZE * 100, 1),
            "segments": _segments(entries),
            "overlaps": _overlaps(entries),
        })
    return {
        "name": plan.get("name", "(unnamed patch plan)"),
        "universes": universes,
        "total_fixtures": total_fixtures,
        "total_used": total_used,
        "total_capacity": DMX_SIZE * max(len(universes), 1),
    }


# --------------------------------------------------------------------------- #
# HTML-generatie (stijltokens inline; volledig zelfstandig)
# --------------------------------------------------------------------------- #
def _esc(s) -> str:
    return html.escape(str(s), quote=True)


# De stijltokens staan hier inline, zodat de output zonder externe
# afhankelijkheid in één stijl staat.
_CSS = """
:root{
  color-scheme:light dark;
  --kleur-papier:#f4efe6;--kleur-papier-diep:#eae2d3;--kleur-inkt:#1c1a17;
  --kleur-inkt-zacht:#4a453d;--kleur-lijn:#ccc2ad;--kleur-accent:#c8501e;
  --kleur-accent-diep:#9a3a12;--kleur-vlek:#2e6c5b;
  --font-display:"Iowan Old Style","Palatino Linotype",Palatino,"Book Antiqua",Georgia,serif;
  --font-tekst:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
  --font-mono:ui-monospace,"SF Mono","Cascadia Code","Roboto Mono",Menlo,monospace;
  --stap--1:clamp(0.80rem,0.77rem + 0.15vw,0.89rem);
  --stap-0:clamp(1.00rem,0.95rem + 0.25vw,1.13rem);
  --stap-1:clamp(1.25rem,1.16rem + 0.45vw,1.55rem);
  --stap-2:clamp(1.56rem,1.41rem + 0.75vw,2.11rem);
  --stap-3:clamp(1.95rem,1.70rem + 1.25vw,2.89rem);
  --stap-4:clamp(2.44rem,2.02rem + 2.10vw,3.95rem);
  --stap-5:clamp(3.05rem,2.35rem + 3.50vw,5.40rem);
  --ruimte-3xs:.25rem;--ruimte-2xs:.5rem;--ruimte-xs:.75rem;--ruimte-s:1rem;
  --ruimte-m:1.5rem;--ruimte-l:2.5rem;--ruimte-xl:4rem;--ruimte-2xl:6.5rem;
  --radius:2px;--lijn-dun:1px solid var(--kleur-lijn);--lijn-dik:2px solid var(--kleur-inkt);
  --breedte-max:74rem;--duur:220ms;--soepel:cubic-bezier(0.22,1,0.36,1);
}
@media (prefers-color-scheme:dark){:root{
  --kleur-papier:#16140f;--kleur-papier-diep:#1f1c15;--kleur-inkt:#ece5d6;
  --kleur-inkt-zacht:#b3a992;--kleur-lijn:#3a352b;--kleur-accent:#e8703f;
  --kleur-accent-diep:#f08a5c;--kleur-vlek:#5aa891;}}
:root[data-thema="donker"]{--kleur-papier:#16140f;--kleur-papier-diep:#1f1c15;
  --kleur-inkt:#ece5d6;--kleur-inkt-zacht:#b3a992;--kleur-lijn:#3a352b;
  --kleur-accent:#e8703f;--kleur-accent-diep:#f08a5c;--kleur-vlek:#5aa891;}
:root[data-thema="licht"]{--kleur-papier:#f4efe6;--kleur-papier-diep:#eae2d3;
  --kleur-inkt:#1c1a17;--kleur-inkt-zacht:#4a453d;--kleur-lijn:#ccc2ad;
  --kleur-accent:#c8501e;--kleur-accent-diep:#9a3a12;--kleur-vlek:#2e6c5b;}
*,*::before,*::after{box-sizing:border-box;}
@media (prefers-reduced-motion:reduce){*{transition-duration:.001ms!important;}}
body{margin:0;background:var(--kleur-papier);color:var(--kleur-inkt);
  font-family:var(--font-tekst);font-size:var(--stap-0);line-height:1.6;
  text-rendering:optimizeLegibility;-webkit-font-smoothing:antialiased;}
h1,h2,h3{font-family:var(--font-display);font-weight:600;line-height:1.05;
  letter-spacing:-0.01em;margin:0;}
.omhulsel{width:min(100% - 2*var(--ruimte-m),var(--breedte-max));margin-inline:auto;}
.label{font-family:var(--font-mono);font-size:var(--stap--1);letter-spacing:0.16em;
  text-transform:uppercase;color:var(--kleur-inkt-zacht);}
:focus-visible{outline:2px solid var(--kleur-accent);outline-offset:3px;}

.kop{border-bottom:var(--lijn-dun);position:sticky;top:0;z-index:10;
  background:color-mix(in srgb,var(--kleur-papier) 88%,transparent);backdrop-filter:blur(8px);}
.kop__rij{display:flex;align-items:baseline;justify-content:space-between;
  gap:var(--ruimte-m);padding-block:var(--ruimte-s);flex-wrap:wrap;}
.merk{font-family:var(--font-display);font-size:var(--stap-1);font-weight:600;letter-spacing:-0.02em;}
.merk span{color:var(--kleur-accent);}
.thema-knop{font-family:var(--font-mono);font-size:var(--stap--1);letter-spacing:0.04em;
  text-transform:uppercase;background:transparent;color:inherit;cursor:pointer;
  border:var(--lijn-dun);border-radius:var(--radius);
  padding:var(--ruimte-3xs) var(--ruimte-2xs);
  transition:border-color var(--duur) var(--soepel),color var(--duur) var(--soepel);}
.thema-knop:hover{border-color:var(--kleur-accent);color:var(--kleur-accent);}

.hero{padding-block:clamp(var(--ruimte-l),6vw,var(--ruimte-xl));position:relative;overflow:hidden;}
.hero__index{font-family:var(--font-mono);font-size:var(--stap--1);color:var(--kleur-inkt-zacht);
  border-top:var(--lijn-dik);padding-top:var(--ruimte-2xs);display:flex;
  justify-content:space-between;margin-bottom:var(--ruimte-m);gap:var(--ruimte-s);}
.hero__titel{font-size:var(--stap-5);max-width:18ch;}
.hero__titel em{font-style:italic;color:var(--kleur-accent);}
.hero::after{content:"";position:absolute;inset:0;z-index:-1;pointer-events:none;
  background-image:linear-gradient(var(--kleur-lijn) 1px,transparent 1px);
  background-size:100% 3.25rem;opacity:.35;
  mask-image:linear-gradient(to bottom,transparent,#000 20%,#000 60%,transparent);}

.kerncijfers{display:grid;gap:0;grid-template-columns:repeat(auto-fit,minmax(9rem,1fr));
  border:var(--lijn-dun);margin-top:var(--ruimte-l);}
.kerncijfer{padding:var(--ruimte-m);border-right:var(--lijn-dun);}
.kerncijfer:last-child{border-right:0;}
.kerncijfer__waarde{font-family:var(--font-display);font-size:var(--stap-3);line-height:1;}
.kerncijfer__waarde span{color:var(--kleur-accent);}
.kerncijfer__label{font-family:var(--font-mono);font-size:var(--stap--1);letter-spacing:0.1em;
  text-transform:uppercase;color:var(--kleur-inkt-zacht);margin-top:var(--ruimte-2xs);}

.universe{padding-block:var(--ruimte-xl);border-top:var(--lijn-dun);}
.universe__kop{display:flex;align-items:baseline;justify-content:space-between;
  gap:var(--ruimte-m);flex-wrap:wrap;margin-bottom:var(--ruimte-m);}
.universe__titel{font-size:var(--stap-4);}
.universe__titel span{color:var(--kleur-accent);}
.universe__meta{font-family:var(--font-mono);font-size:var(--stap--1);color:var(--kleur-inkt-zacht);
  text-align:right;}

.balk{display:flex;width:100%;height:2.5rem;border:var(--lijn-dik);border-radius:var(--radius);
  overflow:hidden;background:var(--kleur-papier-diep);}
.balk__seg{height:100%;min-width:2px;}
.balk__seg--fixture{border-right:1px solid color-mix(in srgb,var(--kleur-papier) 40%,transparent);}
.balk__seg--gat{background:repeating-linear-gradient(45deg,transparent,transparent 5px,
  color-mix(in srgb,var(--kleur-lijn) 60%,transparent) 5px,
  color-mix(in srgb,var(--kleur-lijn) 60%,transparent) 6px);}
.balk__schaal{display:flex;justify-content:space-between;font-family:var(--font-mono);
  font-size:var(--stap--1);color:var(--kleur-inkt-zacht);margin-top:var(--ruimte-3xs);}
.bezetting{font-family:var(--font-mono);font-size:var(--stap--1);color:var(--kleur-inkt-zacht);
  margin-top:var(--ruimte-2xs);}
.bezetting b{color:var(--kleur-inkt);}

.tabelwrap{overflow-x:auto;margin-top:var(--ruimte-m);}
table{width:100%;border-collapse:collapse;font-size:var(--stap-0);}
thead th{font-family:var(--font-mono);font-size:var(--stap--1);letter-spacing:0.08em;
  text-transform:uppercase;color:var(--kleur-inkt-zacht);text-align:left;
  padding:var(--ruimte-2xs) var(--ruimte-s);border-bottom:var(--lijn-dik);white-space:nowrap;}
tbody td{padding:var(--ruimte-2xs) var(--ruimte-s);border-bottom:var(--lijn-dun);vertical-align:top;}
tbody tr:hover{background:var(--kleur-papier-diep);}
.adres{font-family:var(--font-mono);white-space:nowrap;}
.puntje{display:inline-block;width:.65rem;height:.65rem;border-radius:2px;
  margin-right:var(--ruimte-2xs);vertical-align:middle;}
.mono{font-family:var(--font-mono);font-size:var(--stap--1);color:var(--kleur-inkt-zacht);}
.getal{text-align:right;font-family:var(--font-mono);}

.waarschuwing{border:2px solid var(--kleur-accent);border-radius:var(--radius);
  background:color-mix(in srgb,var(--kleur-accent) 12%,var(--kleur-papier));
  padding:var(--ruimte-s) var(--ruimte-m);margin-top:var(--ruimte-m);
  font-family:var(--font-mono);font-size:var(--stap--1);}
.waarschuwing b{color:var(--kleur-accent-diep);}

.leeg{color:var(--kleur-inkt-zacht);font-style:italic;padding-block:var(--ruimte-l);}
.voet{border-top:var(--lijn-dik);padding-block:var(--ruimte-l);margin-top:var(--ruimte-xl);
  color:var(--kleur-inkt-zacht);font-size:var(--stap--1);
  display:flex;justify-content:space-between;flex-wrap:wrap;gap:var(--ruimte-s);}
.voet a{color:var(--kleur-accent);}
"""

_THEMA_JS = """
(function(){
  var knop=document.getElementById('thema');
  if(!knop)return;
  function huidig(){var t=document.documentElement.getAttribute('data-thema');
    if(t)return t;
    return matchMedia('(prefers-color-scheme:dark)').matches?'donker':'licht';}
  function zet(t){document.documentElement.setAttribute('data-thema',t);
    knop.textContent=t==='donker'?'○ light':'● dark';
    try{localStorage.setItem('showops-thema',t);}catch(e){}}
  var opgeslagen;try{opgeslagen=localStorage.getItem('showops-thema');}catch(e){}
  if(opgeslagen)zet(opgeslagen);else knop.textContent=huidig()==='donker'?'○ light':'● dark';
  knop.addEventListener('click',function(){zet(huidig()==='donker'?'licht':'donker');});
})();
"""


def _balk_html(segments: list[dict]) -> str:
    stukken = []
    for s in segments:
        breedte = s["kanalen"] / DMX_SIZE * 100
        if s["soort"] == "fixture":
            titel = (f'{s["label"]} — {s["fixture"]} [{s["mode"]}] · '
                     f'address {s["start"]}–{s["eind"]} ({s["kanalen"]} ch.)')
            stukken.append(
                f'<div class="balk__seg balk__seg--fixture" '
                f'style="flex:0 0 {breedte:.4f}%;background:{s["kleur"]}" '
                f'title="{_esc(titel)}"></div>'
            )
        else:
            titel = f'free — address {s["start"]}–{s["eind"]} ({s["kanalen"]} ch.)'
            stukken.append(
                f'<div class="balk__seg balk__seg--gat" '
                f'style="flex:0 0 {breedte:.4f}%" title="{_esc(titel)}"></div>'
            )
    return "".join(stukken)


def _tabel_html(entries: list[dict], segments: list[dict]) -> str:
    # kleur per fixture-segment op adres koppelen voor het puntje in de tabel
    kleur_op_adres = {s["start"]: s["kleur"] for s in segments if s["soort"] == "fixture"}
    rijen = []
    for e in entries:
        start, eind = _entry_span(e)
        kleur = kleur_op_adres.get(start, "var(--kleur-inkt-zacht)")
        rijen.append(
            "<tr>"
            f'<td class="adres">{start}–{eind}</td>'
            f'<td><span class="puntje" style="background:{kleur}"></span>{_esc(e.get("label", "?"))}</td>'
            f'<td class="mono">{_esc(e.get("fixture", "?"))}</td>'
            f'<td>{_esc(e.get("mode", "?"))}</td>'
            f'<td class="getal">{int(e["footprint"])}</td>'
            "</tr>"
        )
    return (
        '<div class="tabelwrap"><table>'
        "<thead><tr>"
        "<th>Address</th><th>Fixture / label</th><th>Source</th><th>Mode</th><th>Footprint</th>"
        "</tr></thead><tbody>"
        + "".join(rijen)
        + "</tbody></table></div>"
    )


def _universe_html(u: dict) -> str:
    if not u["entries"]:
        return (
            f'<section class="universe" id="universe-{_esc(u["id"])}">'
            f'<div class="universe__kop"><h2 class="universe__titel">'
            f'Universe <span>{_esc(u["id"])}</span></h2></div>'
            '<p class="leeg">No fixtures patched in this universe.</p></section>'
        )
    waarschuwing = ""
    if u["overlaps"]:
        paren = "".join(
            f"<li><b>{_esc(a)}</b> ↔ <b>{_esc(b)}</b></li>" for a, b in u["overlaps"]
        )
        waarschuwing = (
            f'<div class="waarschuwing" role="alert">⚠ Address overlap detected:'
            f'<ul>{paren}</ul></div>'
        )
    return (
        f'<section class="universe" id="universe-{_esc(u["id"])}">'
        '<div class="universe__kop">'
        f'<h2 class="universe__titel">Universe <span>{_esc(u["id"])}</span></h2>'
        f'<div class="universe__meta">{len(u["entries"])} fixtures'
        f'<br>{u["used"]} / {DMX_SIZE} channels · {u["pct"]:g}%</div>'
        "</div>"
        f'<div class="balk" role="img" aria-label="Channel usage universe {_esc(u["id"])}: '
        f'{u["used"]} of {DMX_SIZE} channels used">{_balk_html(u["segments"])}</div>'
        '<div class="balk__schaal"><span>1</span><span>128</span><span>256</span>'
        f'<span>384</span><span>{DMX_SIZE}</span></div>'
        f'<p class="bezetting">Usage: <b>{u["used"]}/{DMX_SIZE}</b> channels '
        f'({u["pct"]:g}%) — {u["vrij"]} free</p>'
        + waarschuwing
        + _tabel_html(u["entries"], u["segments"])
        + "</section>"
    )


def render_html(plan: dict, titel: str | None = None) -> str:
    data = analyse(plan)
    naam = titel or data["name"]
    gegenereerd = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    n_uni = len(data["universes"])
    totaal_pct = (
        round(data["total_used"] / data["total_capacity"] * 100, 1)
        if data["total_capacity"] else 0
    )
    heeft_overlap = any(u["overlaps"] for u in data["universes"])

    kerncijfers = [
        (str(n_uni), "Universes"),
        (str(data["total_fixtures"]), "Fixtures"),
        (str(data["total_used"]), "Channels used"),
        (f"{totaal_pct:g}<span>%</span>", "Average load"),
    ]
    cijfer_html = "".join(
        f'<div class="kerncijfer"><div class="kerncijfer__waarde">{w}</div>'
        f'<div class="kerncijfer__label">{_esc(l)}</div></div>'
        for w, l in kerncijfers
    )

    if data["universes"]:
        secties = "".join(_universe_html(u) for u in data["universes"])
    else:
        secties = '<p class="leeg">This patch plan has no universes yet.</p>'

    overlap_banner = ""
    if heeft_overlap:
        overlap_banner = (
            '<div class="waarschuwing" role="alert" style="margin-top:var(--ruimte-m)">'
            "⚠ <b>Note:</b> this plan has address overlaps — "
            "see the marked universes below.</div>"
        )

    return f"""<!DOCTYPE html>
<html lang="en" data-thema="">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Show-ops — {_esc(naam)}</title>
<meta name="generator" content="showtools dashboard/render.py">
<style>{_CSS}</style>
</head>
<body>
<header class="kop">
  <div class="omhulsel kop__rij">
    <div class="merk">show<span>ops</span> · patch dashboard</div>
    <button class="thema-knop" id="thema" type="button" aria-label="Switch theme">● dark</button>
  </div>
</header>

<main id="inhoud">
  <section class="hero">
    <div class="omhulsel">
      <div class="hero__index"><span>PATCH PLAN</span><span>GENERATED {_esc(gegenereerd)}</span></div>
      <h1 class="hero__titel">{_esc(naam)}</h1>
      <div class="kerncijfers">{cijfer_html}</div>
      {overlap_banner}
    </div>
  </section>

  <div class="omhulsel">
    {secties}
  </div>
</main>

<footer class="voet">
  <div class="omhulsel" style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:var(--ruimte-s);width:min(100% - 2*var(--ruimte-m),var(--breedte-max))">
    <span>Generated by <b>showtools</b> · dashboard/render.py</span>
    <span>DMX universe = {DMX_SIZE} channels</span>
  </div>
</footer>

<script>{_THEMA_JS}</script>
</body>
</html>
"""


class _Parser(argparse.ArgumentParser):
    """ArgumentParser waarin een afkorting van een optie en haar verborgen alias die optie is.

    `--t` past op `--title` en op de alias `--titel`; dat is één optie, dus niet dubbelzinnig. Een
    afkorting die twee verschillende opties raakt, blijft dubbelzinnig. Dezelfde regel als
    lib/opties.py; dit script staat los van lib/, dus een eigen kopie.
    """

    def _get_option_tuples(self, option_string):
        # Per optie één treffer; de gedocumenteerde naam wint van de alias. Elke tuple begint met de
        # actie (3.9–3.11: actie, naam, arg; 3.12+: actie, naam, sep, arg).
        per_optie: dict = {}
        for t in super()._get_option_tuples(option_string):
            hoofd = getattr(t[0], "alias_van", t[0])
            al = per_optie.get(id(hoofd))
            if al is None or (t[0] is hoofd and al[0] is not hoofd):
                per_optie[id(hoofd)] = t
        return list(per_optie.values())


def main(argv: list[str] | None = None) -> int:
    p = _Parser(
        description="Render a showtools patch plan (JSON) as dashboard.html.")
    p.add_argument("plan", help="path to the patch plan JSON")
    p.add_argument("-o", "--output", help="output path (default: dashboard.html next to the plan)")
    titel = p.add_argument("--title", dest="titel", metavar="TITLE", help="title to use instead of the plan name")
    alias = p.add_argument("--titel", dest="titel", metavar="TITLE", help=argparse.SUPPRESS)   # de Nederlandse naam van vroeger
    setattr(alias, "alias_van", titel)
    args = p.parse_args(argv)

    plan_path = Path(args.plan)
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except OSError as e:
        print(f"cannot read plan: {e}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as e:
        print(f"invalid JSON in {plan_path}: {e}", file=sys.stderr)
        return 1

    out_path = Path(args.output) if args.output else plan_path.with_name("dashboard.html")
    html_str = render_html(plan, titel=args.titel)
    out_path.write_text(html_str, encoding="utf-8")
    print(f"dashboard written: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
