"""SCHEDULE AGENT: how long will the work take, and when can it realistically start and finish?
NO LLM inside, on purpose: a schedule is arithmetic on known numbers, so it must be repeatable.

It is the end of a chain of hand-overs between agents:
  Scope agent       -> which jobs                       (which phases exist)
  Cost agent        -> labour hours per job             (how many working days each phase needs)
  Regulation agent  -> tenant notice period (BGB 555c)  (how early the work may start for a tenant)
  Regulation agent  -> grant found                      (a 'apply BEFORE you sign' milestone)

Method:
  working days of a phase = labour hours / (hours per day x crew size), rounded up, at least 1
  phases are put in the usual trade order (rough work first, finishing last: data/schedule_rules.json)
  earliest start = today + max( quotes & booking time + longest material delivery,  tenant notice period )
  finish = start + working days (converted to calendar days) + drying / curing waits
All durations in the JSON file are assumptions, not an official table: confirm with a contractor."""
import json
import math
from datetime import date, timedelta

from pipeline import cost_agent, dbg
from pipeline.config import SCHEDULE_RULES
from pipeline.schemas import CostEstimate, Grant, Notice, Phase, RoomRequest, Schedule


def _rules() -> dict:
    return json.loads(SCHEDULE_RULES.read_text(encoding="utf-8"))


def build(room: RoomRequest, items: list[str], cost: CostEstimate, notice: Notice | None = None,
          grant: Grant | None = None, today: date | None = None) -> Schedule:
    rules, today = _rules(), today or date.today()
    hours_per_day = rules["hours_per_work_day"] * rules["crew_size"]
    cat = cost_agent._catalog()

    # The Cost agent's price lines are named by label; map each one back to its job key (and the set-up line).
    key_of = {cat["setup"]["label"]: "setup", **{it["label"]: key for key, it in cat["items"].items()}}
    line_for = {key_of[line.item]: line for line in cost.lines if line.item in key_of}

    # ===== BREAKPOINT 8 (debug mode): inside the SCHEDULE agent. ======================================
    # `line_for` = labour hours per job (from the Cost agent), `notice` = tenant notice (from the Regulation agent).
    if dbg.attached():
        breakpoint()

    # --- 1. One phase per job, in trade order -------------------------------------------------------
    phases: list[Phase] = []
    for key in ["setup"] + [i for i in items if i in rules["phases"]]:
        line, meta = line_for.get(key), rules["phases"][key]
        if line is None:
            continue
        phases.append(Phase(
            order=meta["order"], name=meta["name"],
            work_days_min=max(1, math.ceil(line.hours_min / hours_per_day)),
            work_days_max=max(1, math.ceil(line.hours_max / hours_per_day)),
            wait_days=meta["wait_days"], lead_days=meta["lead_days"],
            note=f"{line.hours_min}-{line.hours_max} labour hours from the Cost agent"))
    phases.sort(key=lambda p: p.order)

    # --- 2. Durations -------------------------------------------------------------------------------
    work_min, work_max = sum(p.work_days_min for p in phases), sum(p.work_days_max for p in phases)
    waits = sum(p.wait_days for p in phases)
    per_week = rules["workdays_per_week"]
    cal_min = math.ceil(work_min * 7 / per_week) + waits        # working days -> calendar days, plus drying time
    cal_max = math.ceil(work_max * 7 / per_week) + waits

    # --- 3. Earliest start: booking + material delivery, but a tenant's notice period can be longer --
    lead = max((p.lead_days for p in phases), default=0)
    ready_in = rules["prep_days"] + lead
    notice_days = notice.months * 30 if notice else 0
    start = today + timedelta(days=max(ready_in, notice_days))

    # --- 4. Milestones: what has to happen, in which order ------------------------------------------
    milestones = [f"Get 2-3 quotes and book a contractor (about {rules['prep_days']} days)."]
    if grant:
        milestones.append(f"Apply for the {int(grant.rate * 100)} % grant BEFORE you sign the contractor's contract: "
                          "BEG EM section 9.2.1 requires the application before the start of the project, which "
                          "generally means signing the delivery or service contract.")
    if lead:
        milestones.append(f"Order materials with the longest delivery time (about {lead} days).")
    if notice:
        milestones.append(f"The landlord must announce the work in writing at least {notice.months} months before it "
                          f"starts ({notice.section}).")
    milestones.append(f"Work: {work_min}-{work_max} working days, plus {waits} days drying/curing.")

    assumptions = [
        f"{rules['hours_per_work_day']}-hour days, crew of {rules['crew_size']}: {rules['crew_note']}",
        "Durations of phases, drying times and delivery times are typical values, not official figures.",
        rules["_status"],
    ]
    if notice and notice_days > ready_in:
        assumptions.append(f"The {notice.months}-month notice period is longer than booking and delivery "
                           f"({ready_in} days), so it decides the earliest start.")
    return Schedule(phases=phases, work_days_min=work_min, work_days_max=work_max, prep_days=rules["prep_days"],
                    lead_days=lead, notice=notice, start=start,
                    finish_min=start + timedelta(days=cal_min), finish_max=start + timedelta(days=cal_max),
                    milestones=milestones, assumptions=assumptions)

