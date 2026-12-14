"""server.py — minimale lokale web-UI voor showtools (stdlib http.server).

Endpoints:
  GET /                → web/index.html
  GET /api/fixtures    → één pagina fixtures: {total, page, per_page, pages, items}
                         (querystring: q, category, manufacturer, max_weight, max_power,
                         max_channels, min_beam, max_beam, page, per_page; ongeldig → 400)
  GET /api/fixture?key=...  → detail incl. kanalen per mode; past de naam bij meerdere
                         fixtures, dan 409 met {error, candidates}
  GET /api/throw?key=...&distance=12[&angle=][&lumen=][&diameter=]
                       → diameter, oppervlak en geschatte lux per hoek (lib/photometry.py)
  GET /api/plan.export?name=...&console=mvr|ma2|hog
                       → MVR 1.6 of een patchsheet (CSV) voor de tafel (lib/export.py)

Een onbekend /api/-pad geeft 404 met JSON, een onbekende pagina een 404-pagina. Elk antwoord heeft
koppen tegen inlijsten en MIME-sniffing (VEILIGHEIDSKOPPEN); een onverwachte fout wordt een 500
met JSON, met de traceback in de terminal.
"""
from __future__ import annotations

import errno
import io
import json
import socket
import sys
import threading
import time
import traceback
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.library import load_library, matches  # noqa: E402
from lib.search import search, fixture_row  # noqa: E402
from lib import photometry  # noqa: E402
from lib import export as exportlib  # noqa: E402
from lib import patch as patchlib  # noqa: E402
from lib import positie as positielib  # noqa: E402
from lib.plannen import PlanBestaatAl, PlanMap, PlanNietGevonden, standaard_planmap, weergave  # noqa: E402

WEB_DIR = Path(__file__).resolve().parent

# De volledige OFL-set (647 fixtures) als één lijst: het scherm bouwde dan honderden
# kaarten tegelijk. Een pagina is genoeg om te kiezen; de rest komt per pagina.
PER_PAGE_STANDAARD = 60
PER_PAGE_MAX = 500


def _getal(qs: dict, naam: str, soort, standaard=None, minimum=None, maximum=None):
    """Een getal uit de querystring, of de standaard; ValueError met een leesbare reden."""
    ruw = qs.get(naam)
    if ruw in (None, ""):
        return standaard
    try:
        waarde = soort(ruw)
    except ValueError:
        raise ValueError(f"{naam} must be a number, not '{ruw}'") from None
    if (minimum is not None and waarde < minimum) or (maximum is not None and waarde > maximum):
        grens = f"at least {minimum}" if maximum is None else f"between {minimum} and {maximum}"
        raise ValueError(f"{naam} must be {grens}, not {waarde}")
    return waarde


# Patch bewerken laat de server schrijven. Drie grenzen houden dat lokaal:
#  * alleen een Host op deze machine (een andere site die via DNS-rebinding naar 127.0.0.1
#    wijst, stuurt zijn eigen hostnaam mee);
#  * POST alleen als application/json (een andere site kan dat niet sturen zonder een
#    CORS-preflight, en die beantwoordt deze server niet);
#  * een maximale body, en plannamen die niet uit de plannenmap kunnen (lib/plannen.py).
LOKALE_HOSTS = {"127.0.0.1", "localhost", "::1"}
MAX_BODY = 64 * 1024

# Een weigering gaat uit voordat de body gelezen is. Sluit de server dan meteen, dan stuurt
# TCP een RST in plaats van een nette afsluiting, en Windows gooit het antwoord weg voordat
# de client het leest (WinError 10053, gezien in de CI op Windows). Daarom sluit een weigering in
# stappen (RFC 9112 §9.6): alleen de schrijfkant dicht, dan wegleggen wat de client nog
# stuurt tot hij zelf sluit, hooguit zo lang.
WEGLEESTIJD = 2.0

# Op elk antwoord, ook op de foutpagina's van http.server zelf (501 en dergelijke). De
# Host-controle houdt een andere site buiten, maar niet uit een <iframe>: die vraagt gewoon
# 127.0.0.1 op. Zonder deze koppen kan een site de UI onzichtbaar inlijsten en de bezoeker
# op "verwijderen" laten klikken (clickjacking). nosniff: een JSON- of CSV-antwoord nooit als
# HTML laten lezen. Een CSP voor scripts ontbreekt bewust: de UI heeft inline-script, en alles
# wat erin komt gaat door esc().
VEILIGHEIDSKOPPEN = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
}

NIET_GEVONDEN = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Not found — showtools</title></head>
<body style="font:15px/1.5 system-ui, sans-serif; background:#111418; color:#e8ebef; padding:24px">
<h1 style="font-size:24px">This page does not exist</h1>
<p><a href="/" style="color:#5aa9e6">Back to showtools</a></p>
</body>
</html>
""".encode("utf-8")


def _int(body: dict, naam: str, standaard=None, minimum: int = 1) -> int | None:
    """Een geheel getal uit een JSON-body, of de standaard; ValueError met een reden.

    Een veld dat null is, telt als een veld dat ontbreekt: `"count": null` sloeg de standaard over en
    gaf verderop een TypeError, dus een 500.
    """
    waarde = body.get(naam)
    if waarde is None:
        waarde = standaard
    if waarde is None:
        return None
    if isinstance(waarde, bool) or not isinstance(waarde, int):
        raise ValueError(f"{naam} must be an integer, not {waarde!r}")
    if waarde < minimum:
        raise ValueError(f"{naam} must be at least {minimum}, not {waarde}")
    return waarde


def _nodig(body: dict, naam: str) -> int:
    """Een geheel getal dat er moet zijn. Ontbreekt het of is het null, dan een ValueError die het veld
    noemt: een verplaatsing zonder `new_address` gaf een TypeError, dus een 500."""
    waarde = _int(body, naam)
    if waarde is None:
        raise ValueError(f"{naam} is missing")
    return waarde


def _xyz(body: dict, naam: str) -> list[float] | None:
    """Een [x, y, z] in meter uit een JSON-body, of None als het veld ontbreekt of null is."""
    waarde = body.get(naam)
    if waarde is None:
        return None
    try:
        return positielib.controleer_xyz(waarde)
    except ValueError as e:
        raise ValueError(str(e).replace("position", naam, 1)) from None


class Handler(BaseHTTPRequestHandler):
    # serve() zet de echte map; tests zetten een tijdelijke.
    plannen = PlanMap(standaard_planmap())
    _verstuurd = False  # is er voor dit verzoek al een antwoord (deels) weg?
    # Elke verbinding heeft een eigen thread (serve: ThreadingHTTPServer); een verbinding die zo lang
    # niets stuurt, wordt gesloten. Eén stille verbinding legde de hele UI stil.
    timeout = 60
    # Eén wijziging tegelijk: een POST leest een plan, past het aan en schrijft het; twee tegelijk
    # zouden elkaars wijziging overschrijven. Pas ná het lezen van de body, dus een trage client
    # houdt het slot niet vast. Lezen mag tegelijk: PlanMap.schrijf vervangt het bestand in één keer.
    _schrijfslot = threading.Lock()

    def version_string(self) -> str:
        return "showtools"  # niet de Python-versie in elke Server-kop

    def end_headers(self) -> None:
        for kop, waarde in VEILIGHEIDSKOPPEN.items():
            self.send_header(kop, waarde)
        super().end_headers()

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self._verstuurd = True
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for kop, waarde in (extra or {}).items():
            self.send_header(kop, waarde)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _weiger(self, obj: dict, code: int) -> None:
        """Weiger een POST waarvan de body nog ongelezen is, zonder RST (zie WEGLEESTIJD)."""
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(),
                   "application/json; charset=utf-8", {"Connection": "close"})
        try:
            self.connection.shutdown(socket.SHUT_WR)
            einde = time.monotonic() + WEGLEESTIJD
            while True:
                over = einde - time.monotonic()
                if over <= 0:
                    break
                self.connection.settimeout(over)
                if not self.connection.recv(65536):
                    break  # de client heeft gesloten: niets meer ongelezen
        except OSError:
            pass  # time-out of een client die al weg is: dan sluit finish() gewoon

    def _export(self, naam: str, plan: dict, tafel: str) -> None:
        # De naam is door PlanMap gecontroleerd (geen aanhalingstekens of regeleinden).
        try:
            if tafel == "mvr":
                buf = io.BytesIO()
                exportlib.plan_naar_mvr(plan, buf)
                self._send(200, buf.getvalue(), "application/octet-stream",
                           {"Content-Disposition": f'attachment; filename="{naam}.mvr"'})
            else:
                tekst = exportlib.patchsheet(plan, tafel)
                self._send(200, tekst.encode("utf-8"), "text/csv; charset=utf-8",
                           {"Content-Disposition": f'attachment; filename="{naam}-{tafel}.csv"'})
        except ValueError as e:
            self._json({"error": str(e)}, 400)

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip()
        if host.startswith("["):  # [::1]:8600
            naam = host[1:].split("]", 1)[0]
        else:
            naam = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
        return naam.lower() in LOKALE_HOSTS

    def do_GET(self) -> None:  # noqa: N802
        self._zonder_crash(self._verwerk_get)

    def do_POST(self) -> None:  # noqa: N802
        self._zonder_crash(self._verwerk_post)

    def _zonder_crash(self, verwerk) -> None:
        """Een onverwachte fout wordt een 500 met JSON, niet een verbinding zonder antwoord.

        Zonder antwoord bleef de UI hangen zonder melding. De traceback gaat naar de terminal van
        `serve`, zoals de MCP-server dat ook doet. Is de client weg, dan valt er niets te sturen.
        """
        self._verstuurd = False
        try:
            verwerk()
        except ConnectionError:
            raise
        except Exception:  # noqa: BLE001 — één fout mag het verzoek niet zonder antwoord laten
            print(f"showtools web UI: unexpected error on {self.command} {self.path}", file=sys.stderr)
            traceback.print_exc()
            if not self._verstuurd:
                self._json({"error": "internal error in showtools; the details are in the terminal where 'serve' runs"}, 500)

    def _verwerk_post(self) -> None:
        if not self._host_ok():
            self._weiger({"error": "only reachable from this machine"}, 403)
            return
        if self.headers.get_content_type() != "application/json":
            self._weiger({"error": "JSON only (Content-Type: application/json)"}, 415)
            return
        if self.headers.get("Transfer-Encoding"):
            self._weiger({"error": "send the body with a Content-Length"}, 411)
            return
        try:
            lengte = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            lengte = -1
        if lengte < 0 or lengte > MAX_BODY:
            self._weiger({"error": f"body too large (max {MAX_BODY // 1024} KB)"}, 413)
            return
        try:
            body = json.loads(self.rfile.read(lengte) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            self._json({"error": "invalid JSON"}, 400)
            return
        try:
            with self._schrijfslot:
                self._post(urlparse(self.path).path, body)
        except PlanNietGevonden as e:
            self._json({"error": str(e)}, 404)
        except ValueError as e:
            self._json({"error": str(e)}, 400)

    def _post(self, pad: str, body: dict) -> None:
        naam = body.get("name")
        if pad == "/api/plans":
            try:
                self.plannen.nieuw(naam)
            except PlanBestaatAl as e:
                self._json({"error": str(e)}, 409)
                return
            self._json({"name": naam}, 201)
            return
        plan = self.plannen.lees(naam)
        if pad == "/api/plan/add":
            if not isinstance(body.get("fixture"), str) or not isinstance(body.get("mode"), str):
                raise ValueError("fixture and mode are required")
            label = body.get("label")
            if label is not None and not isinstance(label, str):
                raise ValueError("label must be text")
            toegevoegd = patchlib.add_fixture(
                plan, body["fixture"], body["mode"],
                count=_int(body, "count", 1), universe=_int(body, "universe", 1),
                label=label or None, address=_int(body, "address"),
                positie=_xyz(body, "position"), stap=_xyz(body, "step"),
            )
            self.plannen.schrijf(naam, plan)
            self._json({"added": toegevoegd, "plan": weergave(naam, plan)})
            return
        if pad not in ("/api/plan/pos", "/api/plan/remove", "/api/plan/move"):
            self._json({"error": "unknown path"}, 404)
            return
        # Deze drie wijzen één regel aan; zonder universe of adres valt er niets aan te wijzen.
        universe, adres = _nodig(body, "universe"), _nodig(body, "address")
        if pad == "/api/plan/pos":
            if "position" not in body:
                raise ValueError("position is required: [x, y, z] in meters, or null to clear it")
            gezet = patchlib.zet_positie(plan, universe, adres, _xyz(body, "position"))
            self.plannen.schrijf(naam, plan)
            self._json({"set": gezet, "plan": weergave(naam, plan)})
            return
        if pad == "/api/plan/remove":
            weg = patchlib.remove_entry(plan, universe, adres)
            self.plannen.schrijf(naam, plan)
            self._json({"removed": weg, "plan": weergave(naam, plan)})
            return
        nieuw = patchlib.move_entry(plan, universe, adres, _nodig(body, "new_address"), _int(body, "new_universe"))
        self.plannen.schrijf(naam, plan)
        self._json({"moved": nieuw, "plan": weergave(naam, plan)})

    def _verwerk_get(self) -> None:
        if not self._host_ok():
            self._json({"error": "only reachable from this machine"}, 403)
            return
        url = urlparse(self.path)
        qs = {k: v[0] for k, v in parse_qs(url.query).items()}

        if url.path == "/api/plans":
            self._json(self.plannen.lijst())
            return

        if url.path in ("/api/plan", "/api/plan.csv", "/api/plan.export"):
            try:
                plan = self.plannen.lees(qs.get("name", ""))
            except PlanNietGevonden as e:
                self._json({"error": str(e)}, 404)
                return
            except ValueError as e:
                self._json({"error": str(e)}, 400)
                return
            naam = qs["name"]
            if url.path == "/api/plan":
                self._json(weergave(naam, plan))
            elif url.path == "/api/plan.export":
                self._export(naam, plan, qs.get("console", ""))
            else:
                # De naam is door PlanMap gecontroleerd (geen aanhalingstekens of regeleinden).
                self._send(200, patchlib.to_csv(plan).encode("utf-8"), "text/csv; charset=utf-8",
                           {"Content-Disposition": f'attachment; filename="{naam}.csv"'})
            return

        if url.path == "/":
            self._send(200, (WEB_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")
            return

        if url.path == "/api/fixtures":
            # Een ongeldige waarde liet de handler eerder crashen; nu een 400 met de reden.
            try:
                page = _getal(qs, "page", int, 1, minimum=1)
                per_page = _getal(qs, "per_page", int, PER_PAGE_STANDAARD, minimum=1, maximum=PER_PAGE_MAX)
                hits = search(
                    load_library(),
                    query=qs.get("q", ""),
                    category=qs.get("category") or None,
                    manufacturer=qs.get("manufacturer") or None,
                    max_weight=_getal(qs, "max_weight", float),
                    max_power=_getal(qs, "max_power", float),
                    max_channels=_getal(qs, "max_channels", int),
                    min_beam=_getal(qs, "min_beam", float),
                    max_beam=_getal(qs, "max_beam", float),
                )
            except ValueError as e:
                self._json({"error": str(e)}, 400)
                return
            start = (page - 1) * per_page
            self._json({
                "total": len(hits),
                "page": page,
                "per_page": per_page,
                "pages": max(1, -(-len(hits) // per_page)),
                "items": [fixture_row(f) for f in hits[start:start + per_page]],
            })
            return

        if url.path == "/api/fixture":
            fx = self._een_fixture(qs)
            if fx is None:
                return
            row = fixture_row(fx)
            row["modes"] = [
                {"name": m.name, "shortName": m.short_name, "channels": m.channel_labels()}
                for m in fx.modes
            ]
            self._json(row)
            return

        if url.path == "/api/throw":
            fx = self._een_fixture(qs)
            if fx is None:
                return
            try:
                afstand = _getal(qs, "distance", float, minimum=0.01)
                if afstand is None:
                    raise ValueError("distance is missing (in meters)")
                hoek = _getal(qs, "angle", float)
                tabel = photometry.throw_tabel(
                    fx,
                    afstand,
                    hoeken=[hoek] if hoek is not None else None,
                    lumen=_getal(qs, "lumen", float, minimum=0.01),
                    gewenste_diameter=_getal(qs, "diameter", float, minimum=0.01),
                )
            except ValueError as e:
                self._json({"error": str(e)}, 400)
                return
            self._json(tabel)
            return

        if url.path.startswith("/api/"):
            self._json({"error": "unknown path"}, 404)
        else:  # een mens in de browser: een pagina met de weg terug, geen JSON
            self._send(404, NIET_GEVONDEN, "text/html; charset=utf-8")

    def _een_fixture(self, qs: dict):
        """De fixture voor ?key=…, of None nadat de foutrespons al verstuurd is."""
        key = qs.get("key", "")
        if not key:
            self._json({"error": "key is missing"}, 400)
            return None
        hits = matches(load_library(), key)
        if not hits:
            self._json({"error": f"not found: {key}"}, 404)
            return None
        if len(hits) > 1:
            self._json({
                "error": f"several fixtures match '{key}' ({len(hits)}); use the key",
                "candidates": [{"key": f.key, "name": f.name, "manufacturer": f.manufacturer}
                               for f in hits],
            }, 409)
            return None
        return hits[0]

    def log_message(self, fmt, *args):  # stil, op fouten na
        # log_request geeft (verzoek, code, grootte); een time-out logt de stdlib met één argument.
        if len(args) > 1 and str(args[1]).startswith(("4", "5")):
            super().log_message(fmt, *args)


class _Server(ThreadingHTTPServer):
    """Een thread per verbinding, en een wachtrij voor nieuwe verbindingen van 64 in plaats van
    5: een browser opent er zes tegelijk, en bij 20 tegelijk gaven er 2 een 'connection reset'."""
    request_queue_size = 64


def serve(port: int = 8600, plannen: Path | None = None) -> int:
    Handler.plannen = PlanMap(plannen or standaard_planmap())
    try:
        httpd = _Server(("127.0.0.1", port), Handler)
    except OverflowError:   # buiten 0-65535: bind() gaf een traceback
        print(f"error: port must be 1 to 65535 (or 0 for any free port), not {port}", file=sys.stderr)
        return 1
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        print(f"error: port {port} is already in use; choose another with --port", file=sys.stderr)
        return 1
    port = httpd.server_address[1]   # met --port 0 kiest het systeem de poort; in de regel stond dan :0
    print(f"showtools web UI: http://127.0.0.1:{port}  (stop: Ctrl-C)")
    plannenmap = Handler.plannen.map.resolve()
    print(f"patch plans in: {plannenmap}"
          + ("" if plannenmap.is_dir() else "  (not there yet: made when the first plan is saved)"))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
