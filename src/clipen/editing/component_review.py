"""Content checks that keep programme graphics tied to a moment, not a template."""

from collections import Counter

SAME_POSITION_DISTANCE = 0.03
SAME_POSITION_RUN = 3
UNIFORM_DURATION_SHARE = 0.5
UNIFORM_DURATION_MINIMUM = 4


def design_notes(timeline, elements, styles):
    """Advisory findings; heuristics never block delivery on their own."""
    fps = timeline.frame_rate.numerator / timeline.frame_rate.denominator
    ordered = sorted(elements, key=lambda i: (i.start_frame, i.item_id))
    notes = []
    run = []
    for element in ordered:
        profile = styles.get(element.style_id, {})
        point = (profile.get("x"), profile.get("y"))
        if run and None not in point and all(abs(a - b) <= SAME_POSITION_DISTANCE for a, b in zip(point, run[-1][1])):
            run.append((element.item_id, point))
        else:
            if len(run) >= SAME_POSITION_RUN:
                notes.append({"code": "component_position_repeated", "item_ids": [i for i, _ in run]})
            run = [(element.item_id, point)] if None not in point else []
    if len(run) >= SAME_POSITION_RUN:
        notes.append({"code": "component_position_repeated", "item_ids": [i for i, _ in run]})
    if len(ordered) >= UNIFORM_DURATION_MINIMUM:
        duration, count = Counter(round(i.duration_frames / fps * 2) / 2 for i in ordered).most_common(1)[0]
        if count / len(ordered) > UNIFORM_DURATION_SHARE:
            notes.append({"code": "component_duration_uniform", "seconds": duration, "count": count})
    messages = {
        "component_position_repeated": "連續多個元件擺在同一位置。請依每個畫面的人物、物件與空白處重新決定位置。",
        "component_duration_uniform": "多數元件的顯示時長相同，節奏像固定節拍。請依每個瞬間的閱讀需要調整。",
    }
    return [{**note, "message": messages[note["code"]]} for note in notes]
