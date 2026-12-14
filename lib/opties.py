"""Opdrachtregel: een Engelse optie met haar Nederlandse naam van vroeger als verborgen alias.

Elke Nederlandse vlag is een verborgen alias van een Engelse (zelfde dest). Daardoor past een
afkorting als `--pos` op twee namen (`--position`, `--positie`), en argparse weigert haar dan als
dubbelzinnig, terwijl ze vóór de Engelse namen gewoon werkte. `Parser` telt een optie en haar eigen
alias als één optie; een afkorting die twee verschillende opties raakt, blijft dubbelzinnig.

dashboard/render.py heeft hier een eigen kopie van: dat script staat los van lib/.
"""
from __future__ import annotations

import argparse


def hoofdactie(actie: argparse.Action) -> argparse.Action:
    """De gedocumenteerde optie achter `actie`: zichzelf, of de optie waarvan `actie` de alias is."""
    return getattr(actie, "alias_van", actie)


def markeer_alias(alias: argparse.Action, actie: argparse.Action) -> argparse.Action:
    """Leg vast dat `alias` (de oude naam, zelfde dest) dezelfde optie is als `actie`."""
    if alias.dest != actie.dest:
        raise ValueError(f"alias {alias.option_strings} has dest {alias.dest!r}, not {actie.dest!r}")
    setattr(alias, "alias_van", actie)
    return alias


def een_per_optie(tuples: list) -> list:
    """Houd per optie één treffer over; de gedocumenteerde naam wint van de alias.

    Elke tuple begint met de actie (3.9–3.11: actie, naam, arg; 3.12+: actie, naam, sep, arg).
    """
    per_optie: dict = {}
    for t in tuples:
        hoofd = hoofdactie(t[0])
        al = per_optie.get(id(hoofd))
        if al is None or (t[0] is hoofd and al[0] is not hoofd):
            per_optie[id(hoofd)] = t
    return list(per_optie.values())


class Parser(argparse.ArgumentParser):
    """ArgumentParser waarin een afkorting van een optie en haar verborgen alias die optie is.

    Blijven er twee of meer opties over, dan meldt argparse de afkorting als dubbelzinnig, met alleen
    die opties. De subparsers van `add_subparsers` krijgen dezelfde klasse (argparse gebruikt type(self)).
    """

    def _get_option_tuples(self, option_string):
        return een_per_optie(super()._get_option_tuples(option_string))
