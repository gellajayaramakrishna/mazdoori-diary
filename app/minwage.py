"""Legal minimum wage check.

The floor is one full day's minimum wage in paise (MIN_DAILY_WAGE, set to 0 to turn the check off).
The default is Gujarat's lowest rate for unskilled work from 1 Oct 2026 to 31 Mar 2027: Rs 441 basic
+ Rs 72.50 special allowance = Rs 513.50 a day (Zone II). Zone I and skilled work are higher, so a rate
flagged here is below the minimum everywhere in the state: the check never warns about a legal rate.

A day is 8 hours. Fewer hours or a half day get the matching share of the floor.
More than 8 hours is still compared with one day (overtime rules are left to the labour officer),
so the check stays on the safe side.
"""

DAY_HOURS = 8


def due_paise(hours, day_part, floor_paise: int) -> int:
    """The least that this much work may legally pay, in paise."""
    if not floor_paise or floor_paise <= 0:
        return 0
    if hours:
        return round(floor_paise * min(float(hours), DAY_HOURS) / DAY_HOURS)
    if day_part == "half":
        return round(floor_paise / 2)
    return floor_paise


def shortfall_paise(kind: str, hours, day_part, wage_paise: int, floor_paise: int) -> int:
    """How far an agreed wage is below the legal minimum (0 when it is fine or not a work entry)."""
    if kind != "work" or not wage_paise or wage_paise <= 0:
        return 0  # payments, "did not work" (wage 0) and void lines are not wages
    return max(0, due_paise(hours, day_part, floor_paise) - int(wage_paise))
