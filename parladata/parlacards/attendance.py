STATUS_ORDER = ("absent", "partial", "present", "unknown")


def classify_attendance(record, names):
    """Classify only explicit, structured evidence from a minutes record."""
    opening = set(record.get("opening_present") or [])
    absent = set(record.get("absent") or [])
    late = set(record.get("late") or [])
    left_early = set(record.get("left_early") or [])
    all_names = opening | absent | late | left_early
    if any(len(record.get(field) or []) != len(set(record.get(field) or []))
           for field in ("opening_present", "absent", "late", "left_early")):
        raise ValueError("Duplicate attendance name")
    if opening & absent or absent & (late | left_early) or late & left_early:
        raise ValueError("Contradictory attendance evidence")
    statuses = {}
    for name in names:
        if name in absent:
            statuses[name] = "absent"
        elif name in late or name in left_early:
            statuses[name] = "partial"
        elif name in opening:
            statuses[name] = "present"
        else:
            statuses[name] = "unknown"
    return statuses, all_names
