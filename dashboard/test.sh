#!/usr/bin/env bash
# test.sh — controleert dat de show-ops dashboard-renderer draait en valide
# HTML met de juiste velden produceert. Geen dependencies (py + coreutils).
#
# Draaien:  bash dashboard/test.sh
set -u

export PYTHONIOENCODING=utf-8   # Windows-console kan op Unicode crashen
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
PY="${PY:-py}"
command -v "$PY" >/dev/null 2>&1 || PY=python3

fails=0
ok()   { echo "  ok   — $1"; }
fail() { echo "  FAIL — $1"; fails=$((fails + 1)); }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# 1. Klein patchplan opbouwen (incl. een bewuste overlap om de detectie te testen)
PLAN="$TMP/plan.json"
cat > "$PLAN" <<'JSON'
{
  "name": "Test show — small hall",
  "universes": {
    "1": [
      {"label": "LEDpar 1", "fixture": "samples/generic-ledpar", "mode": "8-channel", "address": 1,  "footprint": 8},
      {"label": "LEDpar 2", "fixture": "samples/generic-ledpar", "mode": "8-channel", "address": 9,  "footprint": 8},
      {"label": "Spot 1",   "fixture": "samples/generic-spot",   "mode": "16ch",      "address": 33, "footprint": 16}
    ],
    "2": [
      {"label": "Wash 1", "fixture": "samples/generic-wash-rgbw", "mode": "10ch", "address": 1,  "footprint": 10},
      {"label": "Wash 2", "fixture": "samples/generic-wash-rgbw", "mode": "10ch", "address": 5,  "footprint": 10}
    ]
  }
}
JSON

OUT="$TMP/dashboard.html"

# 2. Renderer draait en geeft exit 0
if "$PY" "$HERE/render.py" "$PLAN" -o "$OUT" >/dev/null 2>"$TMP/err"; then
  ok "renderer exit 0"
else
  fail "renderer exit != 0 ($(cat "$TMP/err"))"
fi

# 3. Output bestaat en is niet leeg
if [ -s "$OUT" ]; then ok "output exists and is not empty"; else fail "no output written"; fi

# 4. Verplichte velden aanwezig
check_bevat() {
  if grep -qF -- "$1" "$OUT"; then ok "contains: $2"; else fail "missing: $2"; fi
}
check_bevat "<!DOCTYPE html>"      "doctype"
check_bevat '<html lang="en"'      "lang=en"
check_bevat "Test show"            "plan name"
check_bevat "Universe"             "universe heading"
check_bevat "<th>Footprint</th>"   "column footprint"
check_bevat "<th>Address</th>"     "column address"
check_bevat "<th>Mode</th>"        "column mode"
check_bevat "1–8"                  "start-end address (1-8)"
check_bevat "balk__seg--fixture"   "visual bar (fixture segment)"
check_bevat "balk__seg--gat"       "visual bar (free gap)"
check_bevat "/512"                 "channel usage x/512"
check_bevat "kerncijfer__waarde"   "key figures block"

# 5. Stijltokens aanwezig
if grep -qF -- "--kleur-accent" "$OUT" && grep -qF -- "--stap-" "$OUT" && grep -qF -- "--ruimte-" "$OUT"; then
  ok "style tokens (--kleur-*/--stap-*/--ruimte-*)"
else
  fail "style tokens missing"
fi

# 6. Dark/light aanwezig
if grep -qF -- 'prefers-color-scheme:dark' "$OUT" && grep -qF -- 'data-thema' "$OUT"; then
  ok "dark/light (media query + data-thema)"
else
  fail "dark/light support missing"
fi

# 7. Overlapdetectie: het bewust botsende universe 2 moet een waarschuwing tonen
if grep -qF -- "Address overlap detected" "$OUT"; then ok "overlap detection reports the clash"; else fail "overlap not reported"; fi

# 8. Tag-balans + valide parse via stdlib HTMLParser
if "$PY" - "$OUT" <<'PYEOF'
import sys
from html.parser import HTMLParser
p = HTMLParser(); p.feed(open(sys.argv[1], encoding="utf-8").read())
s = open(sys.argv[1], encoding="utf-8").read()
assert s.count("<section") == s.count("</section>"), "section tags not balanced"
assert s.count("<table") == s.count("</table>"), "table tags not balanced"
print("  ok   — HTML parse + tag balance")
PYEOF
then :; else fail "HTML parse/tag balance failed"; fi

# 9. --title zet de titel; de oude naam --titel werkt nog, maar --help toont hem niet
for vlag in --title --titel; do
  if "$PY" "$HERE/render.py" "$PLAN" -o "$TMP/titel.html" "$vlag" "Hall A" >/dev/null 2>&1 \
     && grep -qF -- '<h1 class="hero__titel">Hall A</h1>' "$TMP/titel.html"; then
    ok "$vlag sets the title"
  else
    fail "$vlag does not set the title"
  fi
done
HULP="$("$PY" "$HERE/render.py" --help)"
if printf '%s' "$HULP" | grep -qF -- "--title TITLE" && ! printf '%s' "$HULP" | grep -qi -- "titel"; then
  ok "--help shows --title and not --titel"
else
  fail "--help: --title missing or --titel shown"
fi

echo
if [ "$fails" -eq 0 ]; then
  echo "GREEN — all dashboard tests passed"
  exit 0
else
  echo "RED — $fails test(s) failed"
  exit 1
fi
