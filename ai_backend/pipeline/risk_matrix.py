"""How serious is a risk? Two published German schemes, copied exactly. No LLM.

1. Risikomatrix nach Nohl, as published by DGUV / IFA ("Risikomatrix nach Nohl", 09/2020):
   https://www.dguv.de/medien/ifa/de/pra/container/pdf/risikomatrix-nohl.pdf
   Likelihood that the hazard takes effect (4 columns) x possible harm (4 rows) -> green / yellow / red.
   It is a LOOKUP TABLE (not a multiplication). The cells below are copied from the printed matrix.
   Meaning of the colours (DGUV legend):
     green  = "Massnahmen zur Verringerung des Risikos sind nicht erforderlich"
     yellow = "Massnahmen zur Verringerung des Risikos sind angezeigt"
     red    = "Massnahmen zur Verringerung des Risikos sind unverzueglich durchzufuehren"
   Note: the Gefaehrdungsbeurteilung (ArbSchG § 5) prescribes no fixed method; Nohl is one widely used method.

2. UBA Schimmelleitfaden 2024, Kap. 5, Tabelle 8 (PDF pp. 114-115): visible mould by size, for normal living
   rooms (Nutzungsklasse II). The sizes are for orientation, not absolute limits (UBA, same page).
     Kategorie 1  under 20 cm2     normal state / minor: no immediate action usually needed, find the cause
     Kategorie 2  under 0.5 m2     small to medium: stop spreading soon, find and fix the cause
     Kategorie 3  over 0.5 m2      large: stop immediately, fix the cause quickly, specialist company

Which likelihood and harm a rule gets is OUR documented judgement (written next to each rule in risk_agent.py);
the matrix that turns them into a level is the published one."""
from typing import Literal

Likelihood = Literal["very low", "low", "medium", "high"]          # sehr gering, gering, mittel, hoch
Harm = Literal["minor", "moderate", "serious", "fatal"]            # leicht, mittelschwer, schwer, moeglicher Tod
Level = Literal["low", "medium", "high"]                           # green, yellow, red

LIKELIHOOD_DE = {"very low": "sehr gering", "low": "gering", "medium": "mittel", "high": "hoch"}
HARM_DE = {"minor": "leichte Verletzungen oder Erkrankungen", "moderate": "mittelschwere Verletzungen oder Erkrankungen",
           "serious": "schwere Verletzungen oder Erkrankungen", "fatal": "moeglicher Tod, Katastrophe"}

#                     very low  low       medium    high          <- likelihood
NOHL: dict[str, tuple[Level, Level, Level, Level]] = {
    "minor":    ("low",    "low",    "medium", "medium"),
    "moderate": ("low",    "medium", "medium", "high"),
    "serious":  ("medium", "medium", "high",   "high"),
    "fatal":    ("medium", "high",   "high",   "high"),
}
_COLUMN = {"very low": 0, "low": 1, "medium": 2, "high": 3}

ACTION = {"low": "No measures needed to reduce the risk.",
          "medium": "Measures to reduce the risk are advisable.",
          "high": "Measures to reduce the risk must be taken without delay."}

NOHL_SOURCE = "DGUV/IFA, Risikomatrix nach Nohl (09/2020)"
NOHL_URL = "https://www.dguv.de/medien/ifa/de/pra/container/pdf/risikomatrix-nohl.pdf"


def nohl(likelihood: Likelihood, harm: Harm) -> Level:
    """Look up the published matrix."""
    return NOHL[harm][_COLUMN[likelihood]]


# UBA Tabelle 8. Category -> traffic-light level (our presentation of the UBA wording above).
MOULD_LEVEL: dict[int, Level] = {1: "low", 2: "medium", 3: "high"}
MOULD_TEXT = {1: "Kategorie 1 (under 20 cm2): normal state or minor mould",
              2: "Kategorie 2 (under 0.5 m2): small to medium mould",
              3: "Kategorie 3 (over 0.5 m2): large mould"}

# Answers of the twin question "now_mould_size" -> UBA category (None = not known).
MOULD_ANSWERS = {"Smaller than a matchbox (under 20 cm²)": 1,
                 "Up to half a square metre": 2,
                 "More than half a square metre": 3}
