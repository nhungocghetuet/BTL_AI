import unicodedata
from dataclasses import dataclass, field
from typing import TypeAlias

from ortools.sat.python import cp_model

from app.schemas.constraints import (
    ConstraintStrength,
    CountOperator,
    CourseLecturerRule,
    DayRelation,
    DayRelationMode,
    HardTimeRule,
    OptimizerConstraints,
    PreferenceMode,
    TimeTarget,
)
from app.schemas.timetable import (
    Course,
    Meeting,
    SectionOption,
    TimetableData,
    TimeUnit,
    Weekday,
)


OptionKey: TypeAlias = tuple[str, str]
WEEKDAY_TO_INT = {
    "MONDAY": Weekday.MONDAY.value,
    "TUESDAY": Weekday.TUESDAY.value,
    "WEDNESDAY": Weekday.WEDNESDAY.value,
    "THURSDAY": Weekday.THURSDAY.value,
    "FRIDAY": Weekday.FRIDAY.value,
    "SATURDAY": Weekday.SATURDAY.value,
    "SUNDAY": Weekday.SUNDAY.value,
}


@dataclass
class ModelContext:
    model: cp_model.CpModel
    timetable: TimetableData
    constraints: OptimizerConstraints
    selected_course_ids: list[str]
    option_vars: dict[OptionKey, cp_model.IntVar]
    options_by_course: dict[str, list[SectionOption]]
    option_warnings: dict[OptionKey, list[str]]
    warnings: list[str]
    course_day_vars: dict[tuple[str, int], cp_model.IntVar] = field(
        default_factory=dict
    )
    unverified_relation_pairs: dict[
        tuple[OptionKey, OptionKey], list[str]
    ] = field(default_factory=dict)
    objective_added: bool = False


@dataclass
class ModelSolution:
    status: str
    selected_sections: list[OptionKey]
    objective_value: int | None
    solve_time_seconds: float
    warnings: list[str]


def meeting_is_scheduled(meeting: Meeting) -> bool:
    return (
        meeting.schedule_confirmed
        and meeting.weekday is not None
        and meeting.start_unit is not None
        and meeting.end_unit is not None
    )


def _time_ranges_overlap(first: Meeting, second: Meeting) -> bool:
    if first.time_unit is not second.time_unit:
        raise ValueError(
            "A timetable cannot mix time units without an explicit conversion table"
        )
    return (
        first.start_unit is not None
        and first.end_unit is not None
        and second.start_unit is not None
        and second.end_unit is not None
        and first.start_unit <= second.end_unit
        and second.start_unit <= first.end_unit
    )


def _target_unit(target: TimeTarget) -> TimeUnit | None:
    if target.time_range is None:
        return None
    if target.time_range.unit.value not in {unit.value for unit in TimeUnit}:
        raise ValueError(f"Unsupported preference time unit: {target.time_range.unit}")
    return TimeUnit(target.time_range.unit.value)


def meeting_matches_target(meeting: Meeting, target: TimeTarget) -> bool:
    if not meeting_is_scheduled(meeting):
        return False

    if target.days:
        allowed_days = {WEEKDAY_TO_INT[day.value] for day in target.days}
        if meeting.weekday.value not in allowed_days:
            return False

    if target.time_range is not None:
        expected_unit = _target_unit(target)
        if meeting.time_unit is not expected_unit:
            raise ValueError(
                "Preference time unit does not match the timetable time unit"
            )
        return (
            meeting.start_unit is not None
            and meeting.end_unit is not None
            and meeting.start_unit <= target.time_range.end
            and target.time_range.start <= meeting.end_unit
        )

    return True


def _meeting_matches_hard_time_rule(
    meeting: Meeting,
    rule: HardTimeRule,
) -> bool:
    return meeting_matches_target(meeting, rule.target)


def _option_meetings_conflict(option: SectionOption) -> bool:
    scheduled = [meeting for meeting in option.meetings if meeting_is_scheduled(meeting)]
    for index, first in enumerate(scheduled):
        for second in scheduled[index + 1:]:
            if (
                first.weekday == second.weekday
                and _time_ranges_overlap(first, second)
            ):
                return True
    return False


def _validate_timetable_units(timetable: TimetableData) -> None:
    for course in timetable.courses:
        for section in course.sections:
            for meeting in section.meetings:
                if meeting.time_unit is not timetable.time_unit:
                    raise ValueError(
                        "A timetable cannot mix time units without an explicit "
                        "conversion table"
                    )


def normalized_lecturer_name(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).casefold().replace("đ", "d")
    without_accents = "".join(
        char for char in normalized if unicodedata.category(char) != "Mn"
    )
    return " ".join(without_accents.split())


def _children_by_parent(course: Course) -> dict[str, list[str]]:
    section_ids = {section.section_id for section in course.sections}
    children: dict[str, set[str]] = {}
    for group in course.groups:
        if group.parent_section_id not in section_ids:
            raise ValueError(
                f"Unknown parent section {group.parent_section_id} "
                f"for course {course.course_id}"
            )
        for child_id in group.child_section_ids:
            if child_id not in section_ids:
                raise ValueError(
                    f"Unknown child section {child_id} for course {course.course_id}"
                )
            children.setdefault(group.parent_section_id, set()).add(child_id)

    for section in course.sections:
        if section.parent_section_id is None:
            continue
        if section.parent_section_id not in section_ids:
            raise ValueError(
                f"Unknown parent section {section.parent_section_id} "
                f"for child {section.section_id}"
            )
        children.setdefault(section.parent_section_id, set()).add(section.section_id)
    return {parent: sorted(ids) for parent, ids in children.items()}


def build_cp_model(
    timetable: TimetableData,
    selected_course_ids: list[str],
    constraints: OptimizerConstraints | None = None,
) -> ModelContext:
    """Build hard CP-SAT constraints for selecting timetable class combinations.

    For a course with LT parent sections and linked TH/BT children, one parent and
    exactly one child are selected. Soft preferences are retained for objective.py.
    """

    if not selected_course_ids:
        raise ValueError("At least one course must be selected")
    if len(selected_course_ids) != len(set(selected_course_ids)):
        raise ValueError("selected_course_ids must not contain duplicates")

    constraints = constraints or OptimizerConstraints()
    _validate_timetable_units(timetable)

    courses_by_id: dict[str, Course] = {}
    for course in timetable.courses:
        if course.course_id in courses_by_id:
            raise ValueError(f"Duplicate course_id in timetable: {course.course_id}")
        courses_by_id[course.course_id] = course

    missing_courses = [
        course_id for course_id in selected_course_ids if course_id not in courses_by_id
    ]
    if missing_courses:
        raise ValueError(
            f"Selected courses are not present in the timetable: "
            f"{', '.join(missing_courses)}"
        )

    selected_courses = [courses_by_id[course_id] for course_id in selected_course_ids]
    options_by_course: dict[str, list[SectionOption]] = {}
    children_by_course: dict[str, dict[str, list[str]]] = {}
    for course in selected_courses:
        section_ids = [section.section_id for section in course.sections]
        if len(section_ids) != len(set(section_ids)):
            raise ValueError(
                f"Duplicate section_id in course {course.course_id}"
            )
        options_by_course[course.course_id] = course.sections
        children_by_course[course.course_id] = _children_by_parent(course)

    for rule in constraints.per_course:
        if rule.course_id not in selected_course_ids:
            raise ValueError(
                f"Course rule references an unselected course: {rule.course_id}"
            )
    for rule in constraints.per_course_lecturer:
        if rule.course_id not in selected_course_ids:
            raise ValueError(
                f"Lecturer rule references an unselected course: {rule.course_id}"
            )
    for rule in constraints.lecturer_rules:
        if rule.course_id != "*" and rule.course_id not in selected_course_ids:
            raise ValueError(
                f"Lecturer rule references an unselected course: {rule.course_id}"
            )
    for rule in constraints.fixed_sections:
        if rule.course_id not in selected_course_ids:
            raise ValueError(
                f"Fixed section rule references an unselected course: {rule.course_id}"
            )
        if rule.section_id not in {
            section.section_id for section in options_by_course[rule.course_id]
        }:
            raise ValueError(
                f"Unknown section {rule.section_id} for course {rule.course_id}"
            )
    for rule in constraints.course_day_relations:
        for course_id in (rule.course_a_id, rule.course_b_id):
            if course_id not in selected_course_ids:
                raise ValueError(
                    f"Day relation references an unselected course: {course_id}"
                )
    for rule in constraints.pin_sections:
        if rule.course_id not in selected_course_ids:
            raise ValueError(
                f"Pin rule references an unselected course: {rule.course_id}"
            )
        if rule.section_id not in {
            section.section_id for section in options_by_course[rule.course_id]
        }:
            raise ValueError(
                f"Unknown section {rule.section_id} for course {rule.course_id}"
            )
    for rule in constraints.day_relations:
        for course_id in rule.courses:
            if course_id not in selected_course_ids:
                raise ValueError(
                    f"Day relation references an unselected course: {course_id}"
                )
    if constraints.daily_load is not None:
        if timetable.time_unit is TimeUnit.CLOCK:
            raise ValueError(
                "UNIT_MISMATCH: daily load limits require ca or period time units"
            )
        if constraints.daily_load.unit.value != timetable.time_unit.value:
            raise ValueError(
                "UNIT_MISMATCH: Daily load unit does not match timetable"
            )

    for rule in constraints.hard_time_rules:
        expected_unit = _target_unit(rule.target)
        if expected_unit is not None and expected_unit is not timetable.time_unit:
            raise ValueError(
                "Time rule unit does not match the timetable time unit"
            )
    for rule in constraints.avoid_times:
        expected_unit = _target_unit(rule.target)
        if expected_unit is not None and expected_unit is not timetable.time_unit:
            raise ValueError(
                "Time rule unit does not match the timetable time unit"
            )
    for rule in constraints.per_course:
        expected_unit = _target_unit(rule.target)
        if expected_unit is not None and expected_unit is not timetable.time_unit:
            raise ValueError(
                "Course rule unit does not match the timetable time unit"
            )

    model = cp_model.CpModel()
    option_vars: dict[OptionKey, cp_model.IntVar] = {}
    option_warnings: dict[OptionKey, list[str]] = {}
    warnings: list[str] = []
    unverified_relation_pairs: dict[
        tuple[OptionKey, OptionKey], list[str]
    ] = {}

    for course in selected_courses:
        course_vars: list[cp_model.IntVar] = []
        for section in course.sections:
            key = (course.course_id, section.section_id)
            variable = model.new_bool_var(f"choose_{len(option_vars)}")
            option_vars[key] = variable
            course_vars.append(variable)

            section_warnings: list[str] = []
            if any(not meeting_is_scheduled(meeting) for meeting in section.meetings):
                section_warnings.append(
                    f"{course.course_name} ({section.section_id}) has a meeting "
                    "without a confirmed day/time; conflicts and hard time rules "
                    "cannot be fully verified."
                )

            if _option_meetings_conflict(section):
                model.add(variable == 0)
                section_warnings.append(
                    f"{course.course_name} ({section.section_id}) contains "
                    "overlapping meetings and cannot be selected."
                )

            option_warnings[key] = section_warnings

        children_by_parent = children_by_course[course.course_id]
        child_ids = {
            child_id
            for child_ids_for_parent in children_by_parent.values()
            for child_id in child_ids_for_parent
        }
        parent_sections = [
            section
            for section in course.sections
            if section.section_id not in child_ids
        ]
        if not parent_sections:
            raise ValueError(f"Course {course.course_id} has no selectable parent class")
        model.add_exactly_one(
            [
                option_vars[(course.course_id, section.section_id)]
                for section in parent_sections
            ]
        )
        for parent_id, child_ids_for_parent in children_by_parent.items():
            if parent_id not in {
                section.section_id for section in parent_sections
            }:
                raise ValueError(
                    f"Section {parent_id} is both a child and a parent "
                    f"for course {course.course_id}"
                )
            parent_var = option_vars[(course.course_id, parent_id)]
            child_vars = [
                option_vars[(course.course_id, child_id)]
                for child_id in child_ids_for_parent
            ]
            if child_vars:
                model.add(sum(child_vars) == parent_var)

    all_options: list[tuple[OptionKey, SectionOption]] = [
        ((course.course_id, section.section_id), section)
        for course in selected_courses
        for section in course.sections
    ]

    for index, (first_key, first_option) in enumerate(all_options):
        for second_key, second_option in all_options[index + 1:]:
            same_course = first_key[0] == second_key[0]
            if same_course:
                children = children_by_course[first_key[0]]
                parent_child_pair = (
                    second_key[1] in children.get(first_key[1], [])
                    or first_key[1] in children.get(second_key[1], [])
                )
                if not parent_child_pair:
                    continue
            has_conflict = any(
                first_meeting.weekday == second_meeting.weekday
                and _time_ranges_overlap(first_meeting, second_meeting)
                for first_meeting in first_option.meetings
                if meeting_is_scheduled(first_meeting)
                for second_meeting in second_option.meetings
                if meeting_is_scheduled(second_meeting)
            )
            if has_conflict:
                model.add(option_vars[first_key] + option_vars[second_key] <= 1)

    hard_days_off = {WEEKDAY_TO_INT[day.value] for day in constraints.hard_days_off}
    for key, section in all_options:
        variable = option_vars[key]
        scheduled_meetings = [m for m in section.meetings if meeting_is_scheduled(m)]

        for meeting in scheduled_meetings:
            if meeting.weekday.value in hard_days_off:
                model.add(variable == 0)

            for rule in constraints.hard_time_rules:
                matches = _meeting_matches_hard_time_rule(meeting, rule)
                if rule.mode is PreferenceMode.AVOID and matches:
                    model.add(variable == 0)
                elif rule.mode is PreferenceMode.PREFER and not matches:
                    model.add(variable == 0)

        # Yêu cầu bắt buộc theo môn: avoid = không buổi nào khớp,
        # prefer = ít nhất một buổi khớp (môn có thể có nhiều buổi/tuần).
        if scheduled_meetings:
            for rule in constraints.per_course:
                if (
                    rule.strength is not ConstraintStrength.HARD
                    or rule.course_id != key[0]
                ):
                    continue
                matches_any = any(
                    meeting_matches_target(m, rule.target) for m in scheduled_meetings
                )
                if rule.mode is PreferenceMode.AVOID and matches_any:
                    model.add(variable == 0)
                elif rule.mode is PreferenceMode.PREFER and not matches_any:
                    model.add(variable == 0)

        for rule in constraints.per_course_lecturer:
            if rule.course_id != key[0]:
                continue
            known = [
                candidate.lecturer
                for candidate in options_by_course[rule.course_id]
                if candidate.lecturer and candidate.lecturer.strip()
            ]
            requested = normalized_lecturer_name(rule.lecturer)
            if not known:
                option_warnings[key].append(
                    f"{section.course_name} thiếu dữ liệu giảng viên; "
                    "không thể xác minh yêu cầu."
                )
                continue
            if not any(
                normalized_lecturer_name(name) == requested for name in known
            ):
                option_warnings[key].append(
                    f"Không tìm thấy giảng viên '{rule.lecturer}' trong môn "
                    f"{section.course_name}; yêu cầu đã bỏ qua."
                )
                continue
            if not section.lecturer or not section.lecturer.strip():
                option_warnings[key].append(
                    f"{section.course_name} ({section.section_id}) thiếu dữ liệu "
                    "giảng viên; yêu cầu chưa xác minh."
                )
                continue

            matches = normalized_lecturer_name(section.lecturer) == requested
            violates = (
                rule.mode is PreferenceMode.PREFER and not matches
            ) or (
                rule.mode is PreferenceMode.AVOID and matches
            )
            if rule.strength is ConstraintStrength.HARD and violates:
                model.add(variable == 0)

    for rule in constraints.fixed_sections:
        if rule.strength is ConstraintStrength.HARD:
            model.add(option_vars[(rule.course_id, rule.section_id)] == 1)

    for rule in constraints.pin_sections:
        model.add(option_vars[(rule.course_id, rule.section_id)] == 1)
        for parent_id, child_ids in children_by_course[rule.course_id].items():
            if rule.section_id in child_ids:
                model.add(option_vars[(rule.course_id, parent_id)] == 1)
                break

    active_by_day: dict[int, cp_model.IntVar] = {}
    course_day_vars: dict[tuple[str, int], cp_model.IntVar] = {}
    for day in (weekday.value for weekday in Weekday):
        used_for_day: list[cp_model.IntVar] = []
        for course_id in selected_course_ids:
            variables = [
                option_vars[(course_id, section.section_id)]
                for section in options_by_course[course_id]
                if any(
                    meeting_is_scheduled(meeting)
                    and meeting.weekday is not None
                    and meeting.weekday.value == day
                    for meeting in section.meetings
                )
            ]
            used = model.new_bool_var(f"course_day_{course_id}_{day}")
            if variables:
                for option_var in variables:
                    model.add(used >= option_var)
                model.add(used <= sum(variables))
            else:
                model.add(used == 0)
            course_day_vars[(course_id, day)] = used
            used_for_day.append(used)

        variables = used_for_day
        active = model.new_bool_var(f"active_day_{day}")
        if variables:
            for option_var in variables:
                model.add(active >= option_var)
            model.add(active <= sum(variables))
        else:
            model.add(active == 0)
        active_by_day[day] = active

    for rule in constraints.lecturer_rules:
        for key, section in all_options:
            if rule.course_id not in {"*", key[0]}:
                continue
            lecturer = section.lecturer
            if not lecturer or not lecturer.strip():
                option_warnings[key].append(
                    f"{section.course_name} ({section.section_id}) thiếu dữ liệu "
                    f"giảng viên để xác minh '{rule.lecturer}'; lớp được giữ lại."
                )
                continue
            matches = (
                normalized_lecturer_name(lecturer)
                == normalized_lecturer_name(rule.lecturer)
            )
            violates = (
                rule.mode is PreferenceMode.PREFER and not matches
            ) or (
                rule.mode is PreferenceMode.AVOID and matches
            )
            if rule.strength is ConstraintStrength.HARD and violates:
                model.add(option_vars[key] == 0)

    if (
        constraints.days_count is not None
        and constraints.days_count.strength is ConstraintStrength.HARD
    ):
        days_used = sum(active_by_day.values())
        if constraints.days_count.min_days is not None:
            model.add(days_used >= constraints.days_count.min_days)
        if constraints.days_count.max_days is not None:
            model.add(days_used <= constraints.days_count.max_days)

    study_days = constraints.study_days
    if study_days is not None and study_days.strength is ConstraintStrength.HARD:
        active_count = sum(active_by_day.values())
        if study_days.operator is CountOperator.EXACTLY:
            model.add(active_count == study_days.count)
        elif study_days.operator is CountOperator.AT_MOST:
            model.add(active_count <= study_days.count)
        else:
            model.add(active_count >= study_days.count)

    if constraints.daily_load is not None:
        daily = constraints.daily_load
        for day in (weekday.value for weekday in Weekday):
            load_terms: list[cp_model.LinearExpr] = []
            upper_bound = 0
            for course_id in selected_course_ids:
                section_loads = []
                for section in options_by_course[course_id]:
                    units = sum(
                        meeting.end_unit - meeting.start_unit + 1
                        for meeting in section.meetings
                        if meeting_is_scheduled(meeting)
                        and meeting.weekday is not None
                        and meeting.weekday.value == day
                        and meeting.start_unit is not None
                        and meeting.end_unit is not None
                    )
                    section_loads.append(units)
                    if units:
                        load_terms.append(
                            units * option_vars[(course_id, section.section_id)]
                        )
                upper_bound += max(section_loads, default=0)

            daily_load = model.new_int_var(0, upper_bound, f"daily_load_{day}")
            model.add(daily_load == sum(load_terms))
            if daily.strength is ConstraintStrength.HARD:
                if daily.minimum is not None:
                    model.add(daily_load >= daily.minimum * active_by_day[day])
                if daily.maximum is not None:
                    model.add(daily_load <= daily.maximum * active_by_day[day])

    for rule in constraints.course_day_relations:
        for first in options_by_course[rule.course_a_id]:
            first_key = (rule.course_a_id, first.section_id)
            first_days, first_complete = _section_days(first)
            for second in options_by_course[rule.course_b_id]:
                second_key = (rule.course_b_id, second.section_id)
                second_days, second_complete = _section_days(second)
                shared_day = bool(first_days & second_days)
                incomplete = not (first_complete and second_complete)
                if incomplete and not shared_day:
                    unverified_relation_pairs.setdefault(
                        (first_key, second_key), []
                    ).append(
                        f"Không đủ dữ liệu ngày học để xác minh quan hệ "
                        f"{rule.course_a_id}/{rule.course_b_id}."
                    )
                    continue
                violates = (
                    not shared_day
                    if rule.relation is DayRelation.SHARE_DAY
                    else shared_day
                )
                if violates and rule.strength is ConstraintStrength.HARD:
                    model.add(
                        option_vars[first_key] + option_vars[second_key] <= 1
                    )

    for rule in constraints.day_relations:
        if rule.strength is not ConstraintStrength.HARD:
            continue
        if rule.relation is DayRelationMode.DIFFERENT_DAY:
            for day in (weekday.value for weekday in Weekday):
                model.add(
                    sum(
                        course_day_vars[(course_id, day)]
                        for course_id in rule.courses
                    )
                    <= 1
                )
            continue

        common_days: list[cp_model.IntVar] = []
        for day in (weekday.value for weekday in Weekday):
            day_vars = [
                course_day_vars[(course_id, day)] for course_id in rule.courses
            ]
            common = model.new_bool_var(f"common_day_{len(common_days)}_{day}")
            for used in day_vars:
                model.add(common <= used)
            model.add(common >= sum(day_vars) - len(day_vars) + 1)
            common_days.append(common)
        model.add(sum(common_days) >= 1)

    if constraints.daily_load is not None:
        for key, section in all_options:
            if any(not meeting_is_scheduled(meeting) for meeting in section.meetings):
                option_warnings[key].append(
                    f"{section.course_name} ({section.section_id}) có buổi thiếu "
                    "lịch xác nhận; tải ngày chỉ tính các buổi đã xác nhận."
                )

    for section_warnings in option_warnings.values():
        warnings.extend(section_warnings)

    return ModelContext(
        model=model,
        timetable=timetable,
        constraints=constraints,
        selected_course_ids=list(selected_course_ids),
        option_vars=option_vars,
        options_by_course=options_by_course,
        option_warnings=option_warnings,
        warnings=sorted(set(warnings)),
        course_day_vars=course_day_vars,
        unverified_relation_pairs={
            pair: sorted(set(messages))
            for pair, messages in unverified_relation_pairs.items()
        },
    )


def _section_days(section: SectionOption) -> tuple[set[int], bool]:
    days = {
        meeting.weekday.value
        for meeting in section.meetings
        if meeting_is_scheduled(meeting) and meeting.weekday is not None
    }
    complete = all(meeting_is_scheduled(meeting) for meeting in section.meetings)
    return days, complete


def solve_cp_model(
    context: ModelContext,
    *,
    max_time_seconds: float = 10.0,
    num_workers: int = 8,
) -> ModelSolution:
    if max_time_seconds <= 0:
        raise ValueError("max_time_seconds must be positive")
    if num_workers <= 0:
        raise ValueError("num_workers must be positive")

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max_time_seconds
    solver.parameters.num_search_workers = num_workers
    status = solver.solve(context.model)

    status_name = solver.status_name(status)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return ModelSolution(
            status=status_name,
            selected_sections=[],
            objective_value=None,
            solve_time_seconds=solver.wall_time,
            warnings=context.warnings,
        )

    selected_sections = [
        key
        for key, variable in context.option_vars.items()
        if solver.boolean_value(variable)
    ]
    selected_warnings = [
        warning
        for key in selected_sections
        for warning in context.option_warnings[key]
    ]
    selected_keys = set(selected_sections)
    for (first_key, second_key), messages in context.unverified_relation_pairs.items():
        if first_key in selected_keys and second_key in selected_keys:
            selected_warnings.extend(messages)
    return ModelSolution(
        status=status_name,
        selected_sections=selected_sections,
        objective_value=(
            int(round(solver.objective_value))
            if context.objective_added
            else None
        ),
        solve_time_seconds=solver.wall_time,
        warnings=sorted(set(selected_warnings)),
    )
