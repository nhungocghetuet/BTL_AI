from dataclasses import dataclass

from ortools.sat.python import cp_model

from app.schemas.constraints import (
    ConstraintStrength,
    CountOperator,
    DayRelation,
    DayRelationMode,
    PreferenceMode,
)
from app.schemas.timetable import Meeting, Weekday
from app.services.optimizer.model import (
    ModelContext,
    WEEKDAY_TO_INT,
    meeting_is_scheduled,
    meeting_matches_target,
    normalized_lecturer_name,
)


@dataclass
class ObjectiveComponents:
    soft_days_off: cp_model.LinearExpr | int
    avoid_times: cp_model.LinearExpr | int
    compact_days: cp_model.LinearExpr | int
    avoid_gaps: cp_model.LinearExpr | int
    per_course: cp_model.LinearExpr | int
    per_course_lecturer: cp_model.LinearExpr | int
    fixed_sections: cp_model.LinearExpr | int
    study_days: cp_model.LinearExpr | int
    days_count: cp_model.LinearExpr | int
    daily_load: cp_model.LinearExpr | int
    course_day_relations: cp_model.LinearExpr | int

    @property
    def total_penalty(self) -> cp_model.LinearExpr | int:
        return (
            self.soft_days_off
            + self.avoid_times
            + self.compact_days
            + self.avoid_gaps
            + self.per_course
            + self.per_course_lecturer
            + self.fixed_sections
            + self.study_days
            + self.days_count
            + self.daily_load
            + self.course_day_relations
        )


def _add_or_variable(
    model: cp_model.CpModel,
    inputs: list[cp_model.IntVar],
    name: str,
) -> cp_model.IntVar:
    result = model.new_bool_var(name)
    if not inputs:
        model.add(result == 0)
        return result

    for variable in inputs:
        model.add(result >= variable)
    model.add(result <= sum(inputs))
    return result


def _add_and_variable(
    model: cp_model.CpModel,
    inputs: list[cp_model.IntVar],
    name: str,
) -> cp_model.IntVar:
    result = model.new_bool_var(name)
    if not inputs:
        model.add(result == 1)
        return result
    for variable in inputs:
        model.add(result <= variable)
    model.add(result >= sum(inputs) - len(inputs) + 1)
    return result


def meeting_matches_day(meeting: Meeting, day: int) -> bool:
    return (
        meeting_is_scheduled(meeting)
        and meeting.weekday is not None
        and meeting.weekday.value == day
    )


def _add_gap_variables(
    model: cp_model.CpModel,
    occupied_slots: dict[int, cp_model.IntVar],
    day_number: int,
) -> list[cp_model.IntVar]:
    if len(occupied_slots) < 3:
        return []

    slots = sorted(occupied_slots)
    gaps: list[cp_model.IntVar] = []
    for index in range(1, len(slots) - 1):
        slot = slots[index]
        before = _add_or_variable(
            model,
            [occupied_slots[previous] for previous in slots[:index]],
            f"before_{day_number}_{slot}",
        )
        after = _add_or_variable(
            model,
            [occupied_slots[later] for later in slots[index + 1:]],
            f"after_{day_number}_{slot}",
        )
        gap = model.new_bool_var(f"gap_{day_number}_{slot}")
        current_occupied = occupied_slots[slot]
        model.add(gap <= before)
        model.add(gap <= after)
        model.add(gap + current_occupied <= 1)
        model.add(gap >= before + after - current_occupied - 1)
        gaps.append(gap)
    return gaps


def add_preference_objective(context: ModelContext) -> ObjectiveComponents:
    """Minimize weighted violations of soft timetable preferences.

    A soft day-off preference is penalized once for an active day. Time avoidance
    is penalized once per affected meeting. Compactness is measured in active
    weekdays, and gaps are empty ca/period slots between occupied slots.
    """

    if context.objective_added:
        raise ValueError("An objective has already been added to this model")

    constraints = context.constraints
    model = context.model
    day_numbers = [weekday.value for weekday in Weekday]
    slot_option_vars: dict[int, dict[int, list[cp_model.IntVar]]] = {
        day: {} for day in day_numbers
    }

    for course_id in context.selected_course_ids:
        for section in context.options_by_course[course_id]:
            variable = context.option_vars[(course_id, section.section_id)]
            for meeting in section.meetings:
                if not meeting_is_scheduled(meeting):
                    continue
                for slot in range(meeting.start_unit, meeting.end_unit + 1):
                    slot_option_vars[meeting.weekday.value].setdefault(slot, []).append(
                        variable
                    )

    occupied_by_day: dict[int, dict[int, cp_model.IntVar]] = {}
    active_by_day: dict[int, cp_model.IntVar] = {}
    all_gap_vars: list[cp_model.IntVar] = []

    for day in day_numbers:
        possible_slots = slot_option_vars[day]
        if possible_slots:
            first_slot = min(possible_slots)
            last_slot = max(possible_slots)
            occupied_by_day[day] = {
                slot: _add_or_variable(
                    model,
                    possible_slots.get(slot, []),
                    f"occupied_{day}_{slot}",
                )
                for slot in range(first_slot, last_slot + 1)
            }
        else:
            occupied_by_day[day] = {}

        active_by_day[day] = _add_or_variable(
            model,
            list(occupied_by_day[day].values()),
            f"active_{day}",
        )
        all_gap_vars.extend(
            _add_gap_variables(model, occupied_by_day[day], day)
        )

    soft_day_off_terms = [
        preference.weight * active_by_day[WEEKDAY_TO_INT[preference.day.value]]
        for preference in constraints.soft_days_off
    ]

    avoid_time_terms: list[cp_model.LinearExpr] = []
    for preference in constraints.avoid_times:
        for course_id in context.selected_course_ids:
            for section in context.options_by_course[course_id]:
                variable = context.option_vars[(course_id, section.section_id)]
                for meeting in section.meetings:
                    if meeting_matches_target(meeting, preference.target):
                        avoid_time_terms.append(preference.weight * variable)

    compact_day_terms = [
        constraints.weights.compact_days * active
        for active in active_by_day.values()
    ]
    gap_terms = [
        constraints.weights.avoid_gaps * gap
        for gap in all_gap_vars
    ]

    course_rule_terms: list[cp_model.LinearExpr] = []
    for rule in constraints.per_course:
        if rule.strength is not ConstraintStrength.SOFT:
            continue
        if rule.weight is None:
            raise ValueError("A soft course rule requires a weight")

        course_id = rule.course_id
        for section in context.options_by_course[course_id]:
            variable = context.option_vars[(course_id, section.section_id)]
            scheduled = [m for m in section.meetings if meeting_is_scheduled(m)]
            if not scheduled:
                continue
            matches = any(meeting_matches_target(m, rule.target) for m in scheduled)
            violated = (
                (rule.mode is PreferenceMode.PREFER and not matches)
                or (rule.mode is PreferenceMode.AVOID and matches)
            )
            if violated:
                course_rule_terms.append(rule.weight * variable)

    lecturer_terms: list[cp_model.LinearExpr] = []
    for rule in constraints.per_course_lecturer:
        if rule.strength is not ConstraintStrength.SOFT:
            continue
        requested = normalized_lecturer_name(rule.lecturer)
        sections = context.options_by_course[rule.course_id]
        if not any(
            section.lecturer
            and section.lecturer.strip()
            and normalized_lecturer_name(section.lecturer) == requested
            for section in sections
        ):
            continue
        for section in sections:
            if not section.lecturer or not section.lecturer.strip():
                continue
            matches = normalized_lecturer_name(section.lecturer) == requested
            violates = (
                rule.mode is PreferenceMode.PREFER and not matches
            ) or (
                rule.mode is PreferenceMode.AVOID and matches
            )
            if violates:
                lecturer_terms.append(
                    rule.weight
                    * context.option_vars[(rule.course_id, section.section_id)]
                )
    for rule in constraints.lecturer_rules:
        if rule.strength is not ConstraintStrength.SOFT:
            continue
        if rule.weight is None:
            raise ValueError("A soft lecturer rule requires a weight")
        course_ids = (
            context.selected_course_ids
            if rule.course_id == "*"
            else [rule.course_id]
        )
        for course_id in course_ids:
            for section in context.options_by_course[course_id]:
                if not section.lecturer or not section.lecturer.strip():
                    continue
                matches = (
                    normalized_lecturer_name(section.lecturer)
                    == normalized_lecturer_name(rule.lecturer)
                )
                violates = (
                    rule.mode is PreferenceMode.PREFER and not matches
                ) or (
                    rule.mode is PreferenceMode.AVOID and matches
                )
                if violates:
                    lecturer_terms.append(
                        rule.weight
                        * context.option_vars[(course_id, section.section_id)]
                    )

    fixed_section_terms: list[cp_model.LinearExpr] = []
    for rule in constraints.fixed_sections:
        if rule.strength is not ConstraintStrength.SOFT:
            continue
        fixed_var = context.option_vars[(rule.course_id, rule.section_id)]
        not_fixed = model.new_bool_var(
            f"not_fixed_{rule.course_id}_{rule.section_id}_{len(fixed_section_terms)}"
        )
        model.add(not_fixed + fixed_var == 1)
        fixed_section_terms.append(rule.weight * not_fixed)

    study_day_terms: list[cp_model.LinearExpr] = []
    if (
        constraints.study_days is not None
        and constraints.study_days.strength is ConstraintStrength.SOFT
    ):
        rule = constraints.study_days
        active_days = sum(active_by_day.values())
        deviation = model.new_int_var(0, 7, "soft_study_day_deviation")
        if rule.operator is CountOperator.EXACTLY:
            model.add_abs_equality(deviation, active_days - rule.count)
        elif rule.operator is CountOperator.AT_MOST:
            model.add_max_equality(deviation, [0, active_days - rule.count])
        else:
            model.add_max_equality(deviation, [0, rule.count - active_days])
        study_day_terms.append(rule.weight * deviation)

    days_count_terms: list[cp_model.LinearExpr] = []
    if (
        constraints.days_count is not None
        and constraints.days_count.strength is ConstraintStrength.SOFT
    ):
        rule = constraints.days_count
        active_days = sum(active_by_day.values())
        if rule.min_days is not None:
            deficit = model.new_int_var(0, rule.min_days, "soft_min_days_deficit")
            model.add_max_equality(deficit, [0, rule.min_days - active_days])
            days_count_terms.append(rule.weight * deficit)
        if rule.max_days is not None:
            excess = model.new_int_var(
                0, max(0, 7 - rule.max_days), "soft_max_days_excess"
            )
            model.add_max_equality(excess, [0, active_days - rule.max_days])
            days_count_terms.append(rule.weight * excess)

    daily_load_terms: list[cp_model.LinearExpr] = []
    if (
        constraints.daily_load is not None
        and constraints.daily_load.strength is ConstraintStrength.SOFT
    ):
        rule = constraints.daily_load
        for day in day_numbers:
            load_parts: list[cp_model.LinearExpr] = []
            upper_bound = 0
            for course_id in context.selected_course_ids:
                per_section_loads: list[int] = []
                for section in context.options_by_course[course_id]:
                    units = sum(
                        meeting.end_unit - meeting.start_unit + 1
                        for meeting in section.meetings
                        if meeting_matches_day(meeting, day)
                    )
                    per_section_loads.append(units)
                    if units:
                        load_parts.append(
                            units
                            * context.option_vars[(course_id, section.section_id)]
                        )
                upper_bound += max(per_section_loads, default=0)

            load = model.new_int_var(0, upper_bound, f"soft_daily_load_{day}")
            model.add(load == sum(load_parts))
            if rule.minimum is not None:
                deficit = model.new_int_var(
                    0, rule.minimum, f"daily_min_deficit_{day}"
                )
                model.add_max_equality(
                    deficit,
                    [0, rule.minimum * active_by_day[day] - load],
                )
                daily_load_terms.append(rule.weight * deficit)
            if rule.maximum is not None:
                excess_bound = max(0, upper_bound - rule.maximum)
                excess = model.new_int_var(
                    0, excess_bound, f"daily_max_excess_{day}"
                )
                model.add_max_equality(
                    excess,
                    [0, load - rule.maximum * active_by_day[day]],
                )
                daily_load_terms.append(rule.weight * excess)

    relation_terms: list[cp_model.LinearExpr] = []
    for rule_index, rule in enumerate(constraints.course_day_relations):
        if rule.strength is not ConstraintStrength.SOFT:
            continue
        for first in context.options_by_course[rule.course_a_id]:
            first_days = {
                meeting.weekday.value
                for meeting in first.meetings
                if meeting_is_scheduled(meeting) and meeting.weekday is not None
            }
            first_complete = all(
                meeting_is_scheduled(meeting) for meeting in first.meetings
            )
            for second in context.options_by_course[rule.course_b_id]:
                second_days = {
                    meeting.weekday.value
                    for meeting in second.meetings
                    if meeting_is_scheduled(meeting) and meeting.weekday is not None
                }
                second_complete = all(
                    meeting_is_scheduled(meeting) for meeting in second.meetings
                )
                shared_day = bool(first_days & second_days)
                incomplete = not (first_complete and second_complete)
                if incomplete and not shared_day:
                    continue
                violates = (
                    not shared_day
                    if rule.relation is DayRelation.SHARE_DAY
                    else shared_day
                )
                if not violates:
                    continue
                first_var = context.option_vars[
                    (rule.course_a_id, first.section_id)
                ]
                second_var = context.option_vars[
                    (rule.course_b_id, second.section_id)
                ]
                pair = model.new_bool_var(
                    f"soft_day_relation_{rule_index}_{first.section_id}_{second.section_id}"
                )
                model.add(pair <= first_var)
                model.add(pair <= second_var)
                model.add(pair >= first_var + second_var - 1)
                relation_terms.append(rule.weight * pair)

    for rule_index, rule in enumerate(constraints.day_relations):
        if rule.strength is not ConstraintStrength.SOFT:
            continue
        if rule.weight is None:
            raise ValueError("A soft day relation requires a weight")

        if rule.relation is DayRelationMode.SAME_DAY:
            common_days = [
                _add_and_variable(
                    model,
                    [
                        context.course_day_vars[(course_id, day)]
                        for course_id in rule.courses
                    ],
                    f"soft_common_{rule_index}_{day}",
                )
                for day in day_numbers
            ]
            has_common_day = _add_or_variable(
                model, common_days, f"soft_has_common_day_{rule_index}"
            )
            violation = model.new_bool_var(f"soft_same_day_violation_{rule_index}")
            model.add(violation + has_common_day == 1)
        else:
            overlaps = [
                _add_and_variable(
                    model,
                    [
                        context.course_day_vars[(first_id, day)],
                        context.course_day_vars[(second_id, day)],
                    ],
                    f"soft_relation_overlap_{rule_index}_{day}_{first_index}_{second_index}",
                )
                for day in day_numbers
                for first_index, first_id in enumerate(rule.courses)
                for second_index, second_id in enumerate(rule.courses)
                if first_index < second_index
            ]
            violation = _add_or_variable(
                model, overlaps, f"soft_different_day_violation_{rule_index}"
            )
        relation_terms.append(rule.weight * violation)

    components = ObjectiveComponents(
        soft_days_off=sum(soft_day_off_terms),
        avoid_times=sum(avoid_time_terms),
        compact_days=sum(compact_day_terms),
        avoid_gaps=sum(gap_terms),
        per_course=sum(course_rule_terms),
        per_course_lecturer=sum(lecturer_terms),
        fixed_sections=sum(fixed_section_terms),
        study_days=sum(study_day_terms),
        days_count=sum(days_count_terms),
        daily_load=sum(daily_load_terms),
        course_day_relations=sum(relation_terms),
    )
    model.minimize(components.total_penalty)
    context.objective_added = True
    return components
