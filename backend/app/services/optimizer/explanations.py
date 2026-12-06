from app.schemas.constraints import (
    ConstraintStrength,
    DayRelationMode,
    PreferenceMode,
    TimeTarget,
)
from app.schemas.timetable import Meeting, SectionOption, Weekday
from app.services.optimizer.model import (
    ModelContext,
    ModelSolution,
    WEEKDAY_TO_INT,
    meeting_is_scheduled,
    meeting_matches_target,
    normalized_lecturer_name,
)


_DAY_NAMES = {
    Weekday.MONDAY.value: "thứ Hai",
    Weekday.TUESDAY.value: "thứ Ba",
    Weekday.WEDNESDAY.value: "thứ Tư",
    Weekday.THURSDAY.value: "thứ Năm",
    Weekday.FRIDAY.value: "thứ Sáu",
    Weekday.SATURDAY.value: "thứ Bảy",
    Weekday.SUNDAY.value: "Chủ nhật",
}


def _same_lecturer(first: str, second: str) -> bool:
    return normalized_lecturer_name(first) == normalized_lecturer_name(second)


def _target_label(target: TimeTarget) -> str:
    parts = [_DAY_NAMES[WEEKDAY_TO_INT[day.value]] for day in target.days]
    if target.time_range is not None:
        time_range = target.time_range
        unit = "tiết" if time_range.unit.value == "period" else "ca"
        parts.append(f"{unit} {time_range.start}-{time_range.end}")
    return " và ".join(parts)


def _selected_sections(
    context: ModelContext,
    solution: ModelSolution,
) -> dict[str, list[SectionOption]]:
    sections = {
        course_id: {section.section_id: section for section in options}
        for course_id, options in context.options_by_course.items()
    }
    selected: dict[str, list[SectionOption]] = {
        course_id: [] for course_id in context.selected_course_ids
    }
    for course_id, section_id in solution.selected_sections:
        selected[course_id].append(sections[course_id][section_id])
    return selected


def build_schedule_explanation(
    context: ModelContext,
    solution: ModelSolution,
) -> list[str]:
    selected_sections = _selected_sections(context, solution)
    selected_meetings: list[Meeting] = [
        meeting
        for sections in selected_sections.values()
        for section in sections
        for meeting in section.meetings
        if meeting_is_scheduled(meeting)
    ]
    active_days = {
        meeting.weekday.value
        for meeting in selected_meetings
        if meeting.weekday is not None
    }
    explanations = [
        "Lịch thỏa các ràng buộc cứng có thể kiểm tra."
    ]

    for preference in context.constraints.soft_days_off:
        day_number = WEEKDAY_TO_INT[preference.day.value]
        day_name = _DAY_NAMES[day_number]
        if day_number in active_days:
            explanations.append(
                f"Vi phạm mong muốn nghỉ {day_name} "
                f"(+{preference.weight} điểm phạt)."
            )
        else:
            explanations.append(f"Đáp ứng mong muốn nghỉ {day_name}.")

    for preference in context.constraints.avoid_times:
        target = preference.target
        matches = [
            meeting
            for meeting in selected_meetings
            if meeting_matches_target(meeting, target)
        ]
        label = _target_label(target)
        if matches:
            penalty = len(matches) * preference.weight
            explanations.append(
                f"{len(matches)} buổi học nằm trong khung cần tránh {label} "
                f"(+{penalty} điểm phạt)."
            )
        else:
            explanations.append(f"Không có buổi học trong khung cần tránh {label}.")

    compact_weight = context.constraints.weights.compact_days
    if compact_weight:
        penalty = len(active_days) * compact_weight
        explanations.append(
            f"Lịch học trong {len(active_days)} ngày; tiêu chí học dồn ít ngày "
            f"tạo {penalty} điểm phạt."
        )

    gap_weight = context.constraints.weights.avoid_gaps
    if gap_weight:
        gaps_by_day: dict[int, set[int]] = {}
        for day in active_days:
            occupied = {
                slot
                for meeting in selected_meetings
                if (
                    meeting.weekday is not None
                    and meeting.weekday.value == day
                    and meeting.start_unit is not None
                    and meeting.end_unit is not None
                )
                for slot in range(meeting.start_unit, meeting.end_unit + 1)
            }
            if occupied:
                gaps_by_day[day] = (
                    set(range(min(occupied) + 1, max(occupied)))
                    - occupied
                )
        gap_count = sum(len(gaps) for gaps in gaps_by_day.values())
        if gap_count:
            explanations.append(
                f"Có {gap_count} ca/tiết trống giữa các buổi học "
                f"(+{gap_count * gap_weight} điểm phạt)."
            )
        else:
            explanations.append("Không có ca/tiết trống giữa các buổi học.")

    for rule in context.constraints.per_course:
        if rule.strength is not ConstraintStrength.SOFT:
            continue
        course_id = rule.course_id
        sections = selected_sections[course_id]
        scheduled = [
            meeting
            for section in sections
            for meeting in section.meetings
            if meeting_is_scheduled(meeting)
        ]
        if not scheduled:
            continue

        matches = any(meeting_matches_target(m, rule.target) for m in scheduled)
        violated = (
            (rule.mode is PreferenceMode.PREFER and not matches)
            or (rule.mode is PreferenceMode.AVOID and matches)
        )
        mode_label = "ưu tiên" if rule.mode is PreferenceMode.PREFER else "tránh"
        label = _target_label(rule.target)
        if violated:
            explanations.append(
                f"Môn {course_id} không đáp ứng yêu cầu {mode_label} "
                f"{label} (+{rule.weight} điểm phạt)."
            )
        else:
            explanations.append(
                f"Môn {course_id} đáp ứng yêu cầu {mode_label} "
                f"{label}."
            )

    for rule in context.constraints.lecturer_rules:
        course_ids = (
            context.selected_course_ids
            if rule.course_id == "*"
            else [rule.course_id]
        )
        for course_id in course_ids:
            selected = selected_sections[course_id]
            known = [
                section
                for section in selected
                if section.lecturer and section.lecturer.strip()
            ]
            if not known:
                explanations.append(
                    f"Không thể xác minh giảng viên '{rule.lecturer}' "
                    f"cho môn {course_id}; lớp thiếu dữ liệu được giữ lại."
                )
                continue
            matches = [
                section
                for section in known
                if _same_lecturer(section.lecturer or "", rule.lecturer)
            ]
            violated = (
                rule.mode is PreferenceMode.PREFER and not matches
            ) or (
                rule.mode is PreferenceMode.AVOID and bool(matches)
            )
            text = (
                f"Môn {course_id}: "
                f"{'ưu tiên' if rule.mode is PreferenceMode.PREFER else 'tránh'} "
                f"giảng viên {rule.lecturer}"
            )
            if violated and rule.strength is ConstraintStrength.SOFT:
                explanations.append(f"Không đáp ứng {text} (+{rule.weight} điểm phạt).")
            elif violated:
                explanations.append(f"Không đáp ứng {text}.")
            else:
                explanations.append(f"Đáp ứng {text}.")

    for rule in context.constraints.pin_sections:
        explanations.append(
            f"Đã cố định môn {rule.course_id} vào lớp {rule.section_id}."
        )

    if context.constraints.days_count is not None:
        rule = context.constraints.days_count
        count = len(active_days)
        violation = max(0, (rule.min_days or 0) - count) + max(
            0, count - (rule.max_days if rule.max_days is not None else count)
        )
        label = " ".join(
            part
            for part in (
                f"ít nhất {rule.min_days} ngày" if rule.min_days is not None else "",
                f"tối đa {rule.max_days} ngày" if rule.max_days is not None else "",
            )
            if part
        )
        if violation and rule.strength is ConstraintStrength.SOFT:
            explanations.append(
                f"Không đáp ứng yêu cầu học {label} (+{violation * rule.weight} điểm phạt)."
            )
        else:
            explanations.append(
                f"Lịch học {count} ngày; đáp ứng yêu cầu {label}."
            )

    if context.constraints.daily_load is not None:
        rule = context.constraints.daily_load
        unit = "tiết" if rule.unit.value == "period" else "ca"
        loads: dict[int, int] = {}
        for meeting in selected_meetings:
            if (
                meeting.weekday is None
                or meeting.start_unit is None
                or meeting.end_unit is None
            ):
                continue
            loads[meeting.weekday.value] = loads.get(meeting.weekday.value, 0) + (
                meeting.end_unit - meeting.start_unit + 1
            )
        violations = 0
        for load in loads.values():
            if rule.min_per_day is not None:
                violations += max(0, rule.min_per_day - load)
            if rule.max_per_day is not None:
                violations += max(0, load - rule.max_per_day)
        limits = ", ".join(
            text
            for text in (
                f"ít nhất {rule.min_per_day}" if rule.min_per_day is not None else "",
                f"tối đa {rule.max_per_day}" if rule.max_per_day is not None else "",
            )
            if text
        )
        if violations and rule.strength is ConstraintStrength.SOFT:
            explanations.append(
                f"Không đáp ứng giới hạn tải {limits} {unit}/ngày "
                f"(+{violations * rule.weight} điểm phạt)."
            )
        else:
            explanations.append(
                f"Đáp ứng giới hạn tải {limits} {unit}/ngày "
                "(chỉ tính ngày có lịch học)."
            )

    for rule in context.constraints.day_relations:
        course_days = [
            {
                meeting.weekday.value
                for section in selected_sections[course_id]
                for meeting in section.meetings
                if meeting_is_scheduled(meeting) and meeting.weekday is not None
            }
            for course_id in rule.courses
        ]
        if rule.relation is DayRelationMode.SAME_DAY:
            satisfied = bool(set.intersection(*course_days))
            label = "có ngày học chung"
        else:
            satisfied = not any(
                first_days & second_days
                for index, first_days in enumerate(course_days)
                for second_days in course_days[index + 1:]
            )
            label = "không học cùng ngày"
        course_label = ", ".join(rule.courses)
        if not satisfied and rule.strength is ConstraintStrength.SOFT:
            explanations.append(
                f"Môn {course_label} không đáp ứng yêu cầu {label} "
                f"(+{rule.weight} điểm phạt)."
            )
        elif satisfied:
            explanations.append(f"Môn {course_label} đáp ứng yêu cầu {label}.")
        else:
            explanations.append(f"Môn {course_label} vi phạm yêu cầu {label}.")

    if solution.objective_value == 0:
        explanations.append(
            "Không vi phạm sở thích mềm; điểm phạt 0 là tốt nhất."
        )
    elif solution.objective_value is not None:
        explanations.append(
            f"Tổng điểm phạt là {solution.objective_value}; điểm càng thấp càng tốt."
        )
    explanations.extend(solution.warnings)
    return explanations
