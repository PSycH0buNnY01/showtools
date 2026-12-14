#!/usr/bin/env python3
"""De web-UI in een echte browser: wat een unittest niet ziet.

Start de echte server (web/server.py) op een vrije poort, met een kleine eigen bibliotheek en een
tijdelijke plannenmap, en loopt de UI na met Playwright (Chromium), op 390 en op 1280 px breed:

  1. geen horizontale overflow: zoekpagina, details, toevoegen en de patchtabel;
  2. met het toetsenbord naar de details van een fixture (Tab tot de naam, dan Enter);
  3. een fout- en een succesmelding bij toevoegen;
  4. een 404-pagina (HTML, status 404), een favicon zonder extra verzoek, een meta description;
  5. geen JavaScript-fout, ook niet als antwoorden in een andere volgorde terugkomen: een trage
     throw of een trage fixture mag het venster van de volgende fixture niet overschrijven;
  6. een plan bewerken zoals een gebruiker dat doet: maken, toevoegen, positie zetten en wissen,
     verplaatsen en verwijderen (elke POST van de UI, met de velden die de server verwacht), en een
     leeg veld bij toevoegen (aantal, universe) of verplaatsen (adres): een melding, en het plan blijft.

Draaien (Playwright alleen in een wegwerp-omgeving; Chromium eenmalig ophalen):
  uv run --no-project --with 'playwright==1.63.0' playwright install chromium
  uv run --no-project --with 'playwright==1.63.0' python tools/verificatie/ui_toets.py [repo]
Exit 0 als alles klopt.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import sys
import tempfile
import threading
from http.server import HTTPServer
from pathlib import Path

from playwright.async_api import async_playwright

REPO = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from lib import library  # noqa: E402
from lib.plannen import PlanMap  # noqa: E402
from web.server import Handler  # noqa: E402

FOUTEN: list[str] = []
VERTRAGING = 0.6  # seconden: lang genoeg om de volgorde van de antwoorden om te draaien


def controleer(goed: bool, wat: str) -> None:
    print(f"{'ok  ' if goed else 'FAIL'} {wat}")
    if not goed:
        FOUTEN.append(wat)


def _fixture(naam: str, kanalen: int, lens=None, lumen=None) -> str:
    chans = [f"K{i}" for i in range(kanalen)]
    raw = {"name": naam, "categories": ["Moving Head"], "availableChannels": {c: {} for c in chans},
           "modes": [{"name": f"{kanalen}ch", "channels": chans}]}
    if lens:
        raw["physical"] = {"lens": {"degreesMinMax": list(lens)}, "bulb": {"lumens": lumen}}
    return json.dumps(raw)


def server(tmp: Path) -> str:
    # Spot heeft een beamhoek (dus een throw-blok in de details), Par niet.
    for key, naam, k, lens, lumen in (("acme/spot", "Spot", 16, (10, 40), 10000), ("acme/par", "Par", 8, None, None)):
        pad = tmp / "lib" / f"{key}.json"
        pad.parent.mkdir(parents=True, exist_ok=True)
        pad.write_text(_fixture(naam, k, lens, lumen), encoding="utf-8")
    library.DATA_DIRS = [tmp / "lib"]
    Handler.plannen = PlanMap(tmp / "plannen")
    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{httpd.server_address[1]}"


async def overflow(page) -> bool:
    return await page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")


async def dialoog_past(page) -> bool:
    return await page.evaluate("""(() => {
        const d = document.querySelector('dialog[open]');
        if (!d) return false;
        const r = d.getBoundingClientRect();
        return r.left >= 0 && r.right <= innerWidth && d.scrollWidth <= d.clientWidth;
    })()""")


async def breedte(browser, base: str, px: int) -> None:
    ctx = await browser.new_context(viewport={"width": px, "height": 844 if px < 600 else 800})
    page = await ctx.new_page()
    js_fouten: list[str] = []
    page.on("pageerror", lambda e: js_fouten.append(str(e)))
    await page.goto(base + "/")
    await page.wait_for_selector(".card")
    controleer(not await overflow(page), f"{px} px: search page without horizontal overflow")

    # Details met de muis: het venster past.
    await page.locator(".card h3").first.click()
    await page.wait_for_selector("#detail[open]")
    controleer(await dialoog_past(page), f"{px} px: detail window fits")
    await page.keyboard.press("Escape")

    # Details met het toetsenbord: Tab tot de naam van een fixture, dan Enter.
    await page.goto(base + "/")
    await page.wait_for_selector(".card")
    op_naam = False
    for _ in range(40):
        await page.keyboard.press("Tab")
        if await page.evaluate("document.activeElement.matches('.card .kaartnaam')"):
            op_naam = True
            await page.keyboard.press("Enter")
            break
    try:
        await page.wait_for_selector("#detail[open]", timeout=3000)
        geopend = True
    except Exception:  # noqa: BLE001 — Playwright-time-out: het venster ging niet open
        geopend = False
    controleer(op_naam and geopend, f"{px} px: details with the keyboard (Tab, Enter)")
    if geopend:
        await page.keyboard.press("Escape")

    # Patch: een plan kiezen, de tabel, en toevoegen met een fout- en een succesmelding.
    await page.click("#tab-patch")
    await page.wait_for_selector("#plan option:nth-child(2)", state="attached")
    await page.select_option("#plan", index=1)
    await page.wait_for_selector("#plan_inhoud table")
    controleer(not await overflow(page), f"{px} px: patch table without horizontal overflow of the page")
    await page.click("#tab-zoeken")
    await page.locator("[data-plus]").first.click()
    await page.wait_for_selector("#toevoegen[open]")
    controleer(await dialoog_past(page), f"{px} px: add window fits")
    await page.fill("#tv_address", "1")  # bezet: de server weigert
    await page.click("#toevoeg_form button[type=submit]")
    await page.wait_for_function("document.querySelector('#tv_fout').textContent.trim() !== ''")
    controleer("overlap" in await page.text_content("#tv_fout"), f"{px} px: error message for an occupied address")
    await page.fill("#tv_address", "")
    await page.click("#toevoeg_form button[type=submit]")
    await page.wait_for_function("/patched/.test(document.querySelector('#toast').textContent)")
    controleer(True, f"{px} px: success message after adding")

    # Antwoorden in een andere volgorde. Eerst: Spot openen en sluiten terwijl de throw nog onderweg
    # is, dan Par (zonder throw-blok). Daarna: Spot en meteen Par aanklikken, met het antwoord voor
    # Spot als laatste binnen.
    async def traag(route):
        await asyncio.sleep(VERTRAGING)
        await route.continue_()
    sluit = "document.querySelector('#detail').close()"
    await page.evaluate(sluit)
    voor = len(js_fouten)
    await page.route("**/api/throw?*", traag)
    await page.evaluate(f"detail('acme/spot').then(() => {sluit})")
    await page.evaluate("detail('acme/par')")
    await page.wait_for_timeout(int(VERTRAGING * 1000) + 600)
    controleer(await page.text_content("#detail h2") == "Par" and len(js_fouten) == voor,
               f"{px} px: a slow throw for the previous window does not write into the next one")
    await page.unroute("**/api/throw?*")
    await page.evaluate(sluit)
    voor = len(js_fouten)
    spot_traag = lambda url: "/api/fixture?" in url and "acme%2Fspot" in url  # noqa: E731
    await page.route(spot_traag, traag)
    await page.evaluate("detail('acme/spot'); detail('acme/par')")
    await page.wait_for_timeout(int(VERTRAGING * 1000) + 600)
    controleer(await page.text_content("#detail h2") == "Par" and len(js_fouten) == voor,
               f"{px} px: a slow answer for an earlier fixture does not overwrite the window")
    await page.evaluate(sluit)
    # Hetzelfde voor het venster toevoegen (er is een plan gekozen, dus het venster gaat open).
    voor = len(js_fouten)
    await page.evaluate("toevoegDialoog('acme/spot'); toevoegDialoog('acme/par')")
    await page.wait_for_timeout(int(VERTRAGING * 1000) + 600)
    controleer(await page.text_content("#toevoegen h2") == "Par" and len(js_fouten) == voor,
               f"{px} px: a slow answer does not overwrite the add window")
    await page.unroute(spot_traag)
    controleer(not js_fouten, f"{px} px: no JavaScript errors {js_fouten[:2] if js_fouten else ''}".rstrip())
    await ctx.close()


async def patch_bewerken(browser, base: str, plannen: Path) -> None:
    """Elke POST die index.html stuurt, met de velden en sleutels die de server verwacht: een plan
    maken, een fixture toevoegen, een positie zetten en wissen, verplaatsen en verwijderen."""
    ctx = await browser.new_context()
    page = await ctx.new_page()
    js_fouten: list[str] = []
    page.on("pageerror", lambda e: js_fouten.append(str(e)))
    page.on("dialog", lambda d: d.accept())  # confirm() bij verwijderen

    async def wacht(tekst: str, waar: str = "#toast") -> bool:
        try:
            await page.wait_for_function(
                f"document.querySelector({json.dumps(waar)}).textContent.includes({json.dumps(tekst)})", timeout=5000)
            return True
        except Exception:  # noqa: BLE001 — Playwright-time-out: de tekst kwam niet
            return False

    await page.goto(base + "/")
    await page.wait_for_selector(".card")
    await page.click("#tab-patch")
    await page.fill("#nieuw_plan", "Stage")
    await page.click("#maak_plan")
    controleer(await wacht("plan Stage created") and await wacht("Stage is still empty", "#plan_melding"),
               "create a plan in the UI")
    await page.click("#tab-zoeken")
    await page.locator("[data-plus]").first.click()
    await page.wait_for_selector("#toevoegen[open]")
    # Een leeg aantal of een lege universe werd stil 1. Nu een melding, en er komt niets in het plan.
    await page.fill("#tv_count", "")
    await page.click("#toevoeg_form button[type=submit]")
    leeg_aantal = await wacht("fill in the count", "#tv_fout")
    await page.fill("#tv_count", "1")
    await page.fill("#tv_universe", "")
    await page.click("#toevoeg_form button[type=submit]")
    lege_universe = await wacht("fill in the universe", "#tv_fout")
    op_schijf = json.loads((plannen / "Stage.json").read_text(encoding="utf-8"))
    controleer(leeg_aantal and lege_universe and not op_schijf.get("universes"),
               "an empty count or universe in the add form: a message, and nothing is added")
    await page.fill("#tv_universe", "1")
    await page.click("#toevoeg_form button[type=submit]")
    controleer(await wacht("patched in Stage: address 1–"), "add a fixture to the new plan")
    await page.click("#tab-patch")
    await page.wait_for_selector("#plan_inhoud tr[data-address='1']")
    await page.click("#plan_inhoud [data-actie=positie]")
    await page.wait_for_selector("#positie_form")
    for veld, waarde in (("#ps_x", "1.5"), ("#ps_y", "-2"), ("#ps_z", "6")):
        await page.fill(veld, waarde)
    await page.click("#positie_form button[type=submit]")
    controleer(await wacht("1.5 · -2 · 6 m") and await wacht("1.5 · -2 · 6 m", "#plan_inhoud"),
               "set a position in the UI")
    await page.click("#plan_inhoud [data-actie=wis-positie]")
    controleer(await wacht("position cleared"), "clear the position in the UI")
    await page.wait_for_selector("#plan_inhoud [data-actie=wis-positie]", state="detached")
    # Een leeg veld onder "move to" werd 0 ("new_address must be at least 1, not 0"). Nu een melding van de UI.
    await page.locator("#plan_inhoud tr[data-address='1'] input.klein").first.fill("")
    await page.click("#plan_inhoud [data-actie=verplaats]")
    leeg_adres = await wacht("fill in the address and the universe to move to")
    op_schijf = json.loads((plannen / "Stage.json").read_text(encoding="utf-8"))
    controleer(leeg_adres and [e["address"] for e in op_schijf["universes"]["1"]] == [1],
               "an empty address under 'move to': a message, and the fixture stays where it is")
    await page.locator("#plan_inhoud tr[data-address='1'] input.klein").first.fill("100")
    await page.click("#plan_inhoud [data-actie=verplaats]")
    controleer(await wacht("moved to universe 1, address 100"), "move a fixture in the UI")
    await page.wait_for_selector("#plan_inhoud tr[data-address='100']")
    op_schijf = json.loads((plannen / "Stage.json").read_text(encoding="utf-8"))
    controleer([e["address"] for e in op_schijf["universes"]["1"]] == [100]
               and "position" not in op_schijf["universes"]["1"][0], "the plan file after these steps")
    await page.click("#plan_inhoud [data-actie=verwijder]")
    controleer(await wacht("removed") and await wacht("Stage is still empty", "#plan_melding"),
               "remove a fixture in the UI")
    controleer(not js_fouten, f"editing a plan: no JavaScript errors {js_fouten[:2] if js_fouten else ''}".rstrip())
    await ctx.close()


async def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="showtools-ui-"))
    try:
        return await _toets(tmp)
    finally:
        # De server draait in een daemon-thread en stopt met het proces; de map ruimen we zelf op.
        shutil.rmtree(tmp, ignore_errors=True)


async def _toets(tmp: Path) -> int:
    base = server(tmp)
    regel = {"label": "Spot 1", "fixture": "acme/spot", "mode": "16ch", "address": 1, "footprint": 16}
    (tmp / "plannen").mkdir()
    (tmp / "plannen" / "Hall.json").write_text(json.dumps({"name": "Hall", "universes": {"1": [regel]}}),
                                               encoding="utf-8")
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context()
        page = await ctx.new_page()
        await page.goto(base + "/")
        kop = await page.evaluate("""({
            icoon: document.querySelector('link[rel~="icon"]')?.getAttribute('href') || '',
            description: document.querySelector('meta[name="description"]')?.content || '',
        })""")
        controleer(kop["icoon"].startswith("data:"), "favicon as data URI (no request to /favicon.ico)")
        controleer(len(kop["description"]) >= 30, "meta description")
        r = await page.request.get(base + "/does-not-exist")
        controleer(r.status == 404 and r.headers.get("content-type", "").startswith("text/html"),
                   f"404 page: status {r.status}, {r.headers.get('content-type')}")
        await ctx.close()
        for px in (390, 1280):
            await breedte(browser, base, px)
        await patch_bewerken(browser, base, tmp / "plannen")
        await browser.close()
    print(f"\n{'ALL PASSED' if not FOUTEN else f'{len(FOUTEN)} ERROR(S)'}")
    return 1 if FOUTEN else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
