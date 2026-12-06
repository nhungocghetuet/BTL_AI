import asyncio
import unittest

from app.schemas.constraints import (
    ConstraintStrength,
    CourseDayRelationRule,
    CourseLecturerRule,
    DailyLoadLimit,
    DayRelation,
    DayRelationMode,
    DayRelationsRule,
    DaysCountRule,
    FixedSectionRule,
    LecturerRule,
    OptimizerConstraints,
    PinSectionRule,
    PreferenceMode,
    StudyDaysRule,
    TimeUnit as ConstraintTimeUnit,
    Weekday as ConstraintWeekday,
)
from app.schemas.timetable import (
    Course,
    Meeting,
    SectionOption,
    SectionGroup,
    TimetableData,
    TimeUnit,
    Weekday,
)

from app.api.optimize import OptimizeRequest, optimize_timetable
from app.services.optimizer.model import build_cp_model
from app.services.optimizer.explanations import build_schedule_explanation
from app.services.optimizer.topk import solve_top_k
from app.services.ai.preference_parser import (
    SelectedCourse,
    SelectedSection,
    parse_preferences,
)


def scheduled(
    day: Weekday,
    start: int = 1,
    end: int | None = None,
    unit: TimeUnit = TimeUnit.PERIOD,
) -> Meeting:
    return Meeting(
        weekday=day,
        start_unit=start,
        end_unit=start if end is None else end,
        time_unit=unit,
    )


def unknown_meeting() -> Meeting:
    return Meeting(
        weekday=None,
        start_unit=None,
        end_unit=None,
        time_unit=TimeUnit.PERIOD,
        schedule_confirmed=False,
    )


def section(
    course_id: str,
    section_id: str,
    *meetings: Meeting,
    lecturer: str | None = None,
) -> SectionOption:
    return SectionOption(
        section_id=section_id,
        course_id=course_id,
        course_name=course_id,
        meetings=list(meetings) or [unknown_meeting()],
        lecturer=lecturer,
    )


def timetable(
    *courses: Course,
    unit: TimeUnit = TimeUnit.PERIOD,
) -> TimetableData:
    return TimetableData(time_unit=unit, courses=list(courses))


def course(course_id: str, *sections: SectionOption) -> Course:
    return Course(
        course_id=course_id,
        course_name=course_id,
        sections=list(sections),
    )


def solve(data: TimetableData, course_ids: list[str], constraints: OptimizerConstraints):
    context = build_cp_model(data, course_ids, constraints)
    return solve_top_k(context, 1, max_time_seconds=1, num_workers=1)


class FakeLLM:
    def __init__(self, response: dict):
        self.response = response

    async def complete_json(self, *, system_prompt: str, user_prompt: str) -> dict:
        return self.response


class OptimizerExtendedConstraintTests(unittest.TestCase):
    def test_new_lecturer_rule_is_accent_insensitive_and_wildcard_aware(self):
        data = timetable(
            course(
                "A",
                section("A", "A1", scheduled(Weekday.MONDAY), lecturer="Nguyễn Ánh"),
                section("A", "A2", scheduled(Weekday.TUESDAY), lecturer="Trần Minh"),
            ),
            course(
                "B",
                section("B", "B1", scheduled(Weekday.WEDNESDAY), lecturer="Nguyen Anh"),
                section("B", "B2", scheduled(Weekday.THURSDAY), lecturer="Lê Lan"),
            ),
        )
        result = solve(
            data,
            ["A", "B"],
            OptimizerConstraints(
                lecturer_rules=[
                    LecturerRule(
                        course_id="*",
                        lecturer="Nguyen Anh",
                        mode=PreferenceMode.PREFER,
                        strength=ConstraintStrength.HARD,
                    )
                ]
            ),
        )
        self.assertEqual(
            {section_id for _, section_id in result.solutions[0].selected_sections},
            {"A1", "B1"},
        )

        infeasible = solve(
            timetable(
                course(
                    "A",
                    section("A", "A1", scheduled(Weekday.MONDAY), lecturer="Nguyễn Ánh"),
                )
            ),
            ["A"],
            OptimizerConstraints(
                lecturer_rules=[
                    LecturerRule(
                        course_id="A",
                        lecturer="Nguyen Anh",
                        mode=PreferenceMode.AVOID,
                        strength=ConstraintStrength.HARD,
                    )
                ]
            ),
        )
        self.assertEqual(infeasible.status, "INFEASIBLE")

        unknown_metadata = solve(
            timetable(
                course("A", section("A", "A1", scheduled(Weekday.MONDAY)))
            ),
            ["A"],
            OptimizerConstraints(
                lecturer_rules=[
                    LecturerRule(
                        course_id="A",
                        lecturer="Nguyen Anh",
                        mode=PreferenceMode.PREFER,
                        strength=ConstraintStrength.HARD,
                    )
                ]
            ),
        )
        self.assertEqual(unknown_metadata.status, "OPTIMAL")
        self.assertTrue(
            any("thiếu dữ liệu" in warning for warning in unknown_metadata.solutions[0].warnings)
        )

    def test_soft_lecturer_rule_ranks_matching_class_and_keeps_unknown_data(self):
        result = solve(
            timetable(
                course(
                    "A",
                    section("A", "target", scheduled(Weekday.MONDAY), lecturer="Nguyễn Ánh"),
                    section("A", "other", scheduled(Weekday.TUESDAY), lecturer="Trần Minh"),
                    section("A", "unknown", scheduled(Weekday.WEDNESDAY)),
                )
            ),
            ["A"],
            OptimizerConstraints(
                lecturer_rules=[
                    LecturerRule(
                        course_id="A",
                        lecturer="Nguyen Anh",
                        mode=PreferenceMode.PREFER,
                        strength=ConstraintStrength.SOFT,
                        weight=3,
                    )
                ]
            ),
        )
        self.assertEqual(result.solutions[0].selected_sections[0][1], "target")

    def test_days_count_hard_bounds_and_infeasible_exact_count(self):
        data = timetable(
            course(
                "A",
                section("A", "mon", scheduled(Weekday.MONDAY)),
                section("A", "tue", scheduled(Weekday.TUESDAY)),
            ),
            course(
                "B",
                section("B", "mon", scheduled(Weekday.MONDAY, 2)),
                section("B", "wed", scheduled(Weekday.WEDNESDAY)),
            ),
        )
        result = solve(
            data,
            ["A", "B"],
            OptimizerConstraints(
                days_count=DaysCountRule(
                    min_days=2,
                    max_days=2,
                    strength=ConstraintStrength.HARD,
                )
            ),
        )
        self.assertEqual(result.status, "OPTIMAL")
        self.assertEqual(result.solutions[0].objective_value, 0)

        impossible = solve(
            timetable(course("A", section("A", "mon", scheduled(Weekday.MONDAY)))),
            ["A"],
            OptimizerConstraints(
                days_count=DaysCountRule(
                    min_days=2,
                    max_days=2,
                    strength=ConstraintStrength.HARD,
                )
            ),
        )
        self.assertEqual(impossible.status, "INFEASIBLE")

    def test_soft_days_count_penalizes_distance_from_range(self):
        result = solve(
            timetable(
                course(
                    "A",
                    section("A", "one-day", scheduled(Weekday.MONDAY)),
                    section(
                        "A",
                        "two-days",
                        scheduled(Weekday.MONDAY),
                        scheduled(Weekday.TUESDAY),
                    ),
                )
            ),
            ["A"],
            OptimizerConstraints(
                days_count=DaysCountRule(
                    min_days=2,
                    strength=ConstraintStrength.SOFT,
                    weight=4,
                )
            ),
        )
        self.assertEqual(result.solutions[0].selected_sections[0][1], "two-days")

    def test_pin_sections_selects_parent_and_requested_child(self):
        parent = section("A", "A01", scheduled(Weekday.MONDAY))
        child_one = SectionOption(
            section_id="A01.TH1",
            course_id="A",
            course_name="A",
            meetings=[scheduled(Weekday.TUESDAY)],
            parent_section_id="A01",
        )
        child_two = SectionOption(
            section_id="A01.TH2",
            course_id="A",
            course_name="A",
            meetings=[scheduled(Weekday.WEDNESDAY)],
            parent_section_id="A01",
        )
        data = timetable(
            Course(
                course_id="A",
                course_name="A",
                sections=[parent, child_one, child_two],
                groups=[
                    SectionGroup(
                        group_id="A01",
                        course_id="A",
                        parent_section_id="A01",
                        child_section_ids=["A01.TH1", "A01.TH2"],
                    )
                ],
            )
        )
        result = solve(
            data,
            ["A"],
            OptimizerConstraints(
                pin_sections=[
                    PinSectionRule(course_id="A", section_id="A01.TH2")
                ]
            ),
        )
        self.assertEqual(
            set(result.solutions[0].selected_sections),
            {("A", "A01"), ("A", "A01.TH2")},
        )

        parent_pin = solve(
            data,
            ["A"],
            OptimizerConstraints(
                pin_sections=[PinSectionRule(course_id="A", section_id="A01")]
            ),
        )
        self.assertIn(("A", "A01"), parent_pin.solutions[0].selected_sections)
        self.assertEqual(
            sum(
                section_id.startswith("A01.TH")
                for _, section_id in parent_pin.solutions[0].selected_sections
            ),
            1,
        )

        conflict = solve(
            data,
            ["A"],
            OptimizerConstraints(
                pin_sections=[
                    PinSectionRule(course_id="A", section_id="A01.TH1"),
                    PinSectionRule(course_id="A", section_id="A01.TH2"),
                ]
            ),
        )
        self.assertEqual(conflict.status, "INFEASIBLE")

    def test_daily_load_units_and_minimum_excludes_days_off(self):
        data = timetable(
            course(
                "A",
                section(
                    "A",
                    "A1",
                    scheduled(Weekday.MONDAY, 1, 2, TimeUnit.CA),
                ),
            ),
            unit=TimeUnit.CA,
        )
        result = solve(
            data,
            ["A"],
            OptimizerConstraints(
                daily_load=DailyLoadLimit(
                    unit=ConstraintTimeUnit.CA,
                    min_per_day=2,
                )
            ),
        )
        self.assertEqual(result.status, "OPTIMAL")
        self.assertEqual(result.solutions[0].objective_value, 0)

        with self.assertRaisesRegex(ValueError, "UNIT_MISMATCH"):
            build_cp_model(
                timetable(course("A", section("A", "A1", scheduled(Weekday.MONDAY)))),
                ["A"],
                OptimizerConstraints(
                    daily_load=DailyLoadLimit(
                        unit=ConstraintTimeUnit.CA,
                        max_per_day=2,
                    )
                ),
            )

        active_day_too_light = solve(
            timetable(course("A", section("A", "A1", scheduled(Weekday.MONDAY)))),
            ["A"],
            OptimizerConstraints(
                daily_load=DailyLoadLimit(
                    unit=ConstraintTimeUnit.PERIOD,
                    min_per_day=2,
                )
            ),
        )
        self.assertEqual(active_day_too_light.status, "INFEASIBLE")

    def test_soft_daily_load_prefers_heavier_active_day_but_ignores_days_off(self):
        result = solve(
            timetable(
                course(
                    "A",
                    section("A", "short", scheduled(Weekday.MONDAY)),
                    section("A", "long", scheduled(Weekday.MONDAY, 1, 2)),
                )
            ),
            ["A"],
            OptimizerConstraints(
                daily_load=DailyLoadLimit(
                    unit=ConstraintTimeUnit.PERIOD,
                    min_per_day=2,
                    strength=ConstraintStrength.SOFT,
                    weight=2,
                )
            ),
        )
        self.assertEqual(result.solutions[0].selected_sections[0][1], "long")
        self.assertEqual(result.solutions[0].objective_value, 0)

    def test_day_relations_hard_with_multiple_weekly_meetings_and_infeasible_case(self):
        shared = solve(
            timetable(
                course(
                    "A",
                    section(
                        "A",
                        "A1",
                        scheduled(Weekday.MONDAY),
                        scheduled(Weekday.WEDNESDAY),
                    ),
                ),
                course(
                    "B",
                    section(
                        "B",
                        "B1",
                        scheduled(Weekday.MONDAY, 2),
                        scheduled(Weekday.THURSDAY),
                    ),
                ),
            ),
            ["A", "B"],
            OptimizerConstraints(
                day_relations=[
                    DayRelationsRule(
                        courses=["A", "B"],
                        relation=DayRelationMode.SAME_DAY,
                        strength=ConstraintStrength.HARD,
                    )
                ]
            ),
        )
        self.assertEqual(shared.status, "OPTIMAL")

        impossible = solve(
            timetable(
                course(
                    "A",
                    section(
                        "A",
                        "A1",
                        scheduled(Weekday.MONDAY),
                        scheduled(Weekday.WEDNESDAY),
                    ),
                ),
                course(
                    "B",
                    section(
                        "B",
                        "B1",
                        scheduled(Weekday.TUESDAY),
                        scheduled(Weekday.THURSDAY),
                    ),
                ),
            ),
            ["A", "B"],
            OptimizerConstraints(
                day_relations=[
                    DayRelationsRule(
                        courses=["A", "B"],
                        relation=DayRelationMode.SAME_DAY,
                        strength=ConstraintStrength.HARD,
                    )
                ]
            ),
        )
        self.assertEqual(impossible.status, "INFEASIBLE")

    def test_hard_different_day_relation_satisfied_and_infeasible(self):
        separate = solve(
            timetable(
                course("A", section("A", "A1", scheduled(Weekday.MONDAY))),
                course("B", section("B", "B1", scheduled(Weekday.TUESDAY))),
            ),
            ["A", "B"],
            OptimizerConstraints(
                day_relations=[
                    DayRelationsRule(
                        courses=["A", "B"],
                        relation=DayRelationMode.DIFFERENT_DAY,
                        strength=ConstraintStrength.HARD,
                    )
                ]
            ),
        )
        self.assertEqual(separate.status, "OPTIMAL")

        conflict = solve(
            timetable(
                course("A", section("A", "A1", scheduled(Weekday.MONDAY))),
                course("B", section("B", "B1", scheduled(Weekday.MONDAY, 2))),
            ),
            ["A", "B"],
            OptimizerConstraints(
                day_relations=[
                    DayRelationsRule(
                        courses=["A", "B"],
                        relation=DayRelationMode.DIFFERENT_DAY,
                        strength=ConstraintStrength.HARD,
                    )
                ]
            ),
        )
        self.assertEqual(conflict.status, "INFEASIBLE")

    def test_soft_day_relation_affects_ranking(self):
        result = solve(
            timetable(
                course("A", section("A", "A1", scheduled(Weekday.MONDAY))),
                course(
                    "B",
                    section("B", "shared", scheduled(Weekday.MONDAY, 2)),
                    section("B", "separate", scheduled(Weekday.TUESDAY)),
                ),
            ),
            ["A", "B"],
            OptimizerConstraints(
                day_relations=[
                    DayRelationsRule(
                        courses=["A", "B"],
                        relation=DayRelationMode.DIFFERENT_DAY,
                        strength=ConstraintStrength.SOFT,
                        weight=3,
                    )
                ]
            ),
        )
        self.assertEqual(result.solutions[0].selected_sections[1][1], "separate")

    def test_explanation_reports_new_soft_rules_and_pinned_section(self):
        data = timetable(
            course(
                "A",
                section("A", "A1", scheduled(Weekday.MONDAY, 1, 2), lecturer="Dr. Minh"),
            ),
            course("B", section("B", "B1", scheduled(Weekday.TUESDAY))),
        )
        constraints = OptimizerConstraints(
            lecturer_rules=[
                LecturerRule(
                    course_id="A",
                    lecturer="Dr. Lan",
                    mode=PreferenceMode.PREFER,
                    strength=ConstraintStrength.SOFT,
                    weight=2,
                )
            ],
            days_count=DaysCountRule(
                min_days=3,
                strength=ConstraintStrength.SOFT,
                weight=2,
            ),
            daily_load=DailyLoadLimit(
                unit=ConstraintTimeUnit.PERIOD,
                max_per_day=1,
                strength=ConstraintStrength.SOFT,
                weight=2,
            ),
            day_relations=[
                DayRelationsRule(
                    courses=["A", "B"],
                    relation=DayRelationMode.SAME_DAY,
                    strength=ConstraintStrength.SOFT,
                    weight=2,
                )
            ],
            pin_sections=[PinSectionRule(course_id="A", section_id="A1")],
        )
        context = build_cp_model(data, ["A", "B"], constraints)
        result = solve_top_k(context, 1, max_time_seconds=1, num_workers=1)
        explanation = build_schedule_explanation(context, result.solutions[0])
        joined = " ".join(explanation)
        self.assertIn("Dr. Lan", joined)
        self.assertIn("ít nhất 3 ngày", joined)
        self.assertIn("tối đa 1 tiết/ngày", joined)
        self.assertIn("có ngày học chung", joined)
        self.assertIn("cố định môn A vào lớp A1", joined)

    def test_lecturer_match_is_required_but_unmatched_name_warns_and_is_ignored(self):
        data = timetable(
            course(
                "A",
                section("A", "A1", scheduled(Weekday.MONDAY), lecturer="Dr. Lan"),
                section("A", "A2", scheduled(Weekday.TUESDAY), lecturer="Dr. Minh"),
            )
        )
        required = OptimizerConstraints(
            per_course_lecturer=[
                CourseLecturerRule(
                    course_id="A",
                    lecturer="dr. lan",
                    mode=PreferenceMode.PREFER,
                    strength=ConstraintStrength.HARD,
                )
            ]
        )
        result = solve(data, ["A"], required)
        self.assertEqual(result.solutions[0].selected_sections[0][1], "A1")

        unmatched = required.model_copy(deep=True)
        unmatched.per_course_lecturer[0].lecturer = "Dr. Unknown"
        result = solve(data, ["A"], unmatched)
        self.assertEqual(result.status, "OPTIMAL")
        self.assertTrue(any("Không tìm thấy giảng viên" in warning for warning in result.solutions[0].warnings))

    def test_soft_lecturer_preference_affects_ranking(self):
        data = timetable(
            course(
                "A",
                section("A", "A1", scheduled(Weekday.MONDAY), lecturer="Dr. Lan"),
                section("A", "A2", scheduled(Weekday.TUESDAY), lecturer="Dr. Minh"),
            )
        )
        result = solve(
            data,
            ["A"],
            OptimizerConstraints(
                per_course_lecturer=[
                    CourseLecturerRule(
                        course_id="A",
                        lecturer="Dr. Lan",
                        mode=PreferenceMode.PREFER,
                        strength=ConstraintStrength.SOFT,
                        weight=4,
                    )
                ]
            ),
        )
        self.assertEqual(result.solutions[0].selected_sections[0][1], "A1")

    def test_missing_lecturer_metadata_is_reported_without_making_model_infeasible(self):
        result = solve(
            timetable(
                course(
                    "A",
                    section("A", "A1", scheduled(Weekday.MONDAY)),
                    section("A", "A2", scheduled(Weekday.TUESDAY)),
                )
            ),
            ["A"],
            OptimizerConstraints(
                per_course_lecturer=[
                    CourseLecturerRule(
                        course_id="A",
                        lecturer="Dr. Lan",
                        mode=PreferenceMode.PREFER,
                        strength=ConstraintStrength.HARD,
                    )
                ]
            ),
        )
        self.assertEqual(result.status, "OPTIMAL")
        self.assertTrue(any("thiếu dữ liệu giảng viên" in warning for warning in result.solutions[0].warnings))

    def test_hard_study_day_count_and_infeasible_count(self):
        data = timetable(
            course(
                "A",
                section("A", "A1", scheduled(Weekday.MONDAY)),
            ),
            course(
                "B",
                section("B", "B1", scheduled(Weekday.TUESDAY)),
            ),
        )
        result = solve(
            data,
            ["A", "B"],
            OptimizerConstraints(
                study_days=StudyDaysRule(
                    count=2,
                    strength=ConstraintStrength.HARD,
                )
            ),
        )
        self.assertEqual(result.status, "OPTIMAL")

        impossible = solve(
            timetable(
                course(
                    "A",
                    section("A", "A1", scheduled(Weekday.MONDAY)),
                )
            ),
            ["A"],
            OptimizerConstraints(
                study_days=StudyDaysRule(
                    count=2,
                    strength=ConstraintStrength.HARD,
                )
            ),
        )
        self.assertEqual(impossible.status, "INFEASIBLE")

    def test_soft_study_days_and_day_relation_affect_ranking(self):
        study_days = solve(
            timetable(
                course(
                    "A",
                    section("A", "one-day", scheduled(Weekday.MONDAY)),
                    section(
                        "A",
                        "two-days",
                        scheduled(Weekday.MONDAY),
                        scheduled(Weekday.TUESDAY),
                    ),
                )
            ),
            ["A"],
            OptimizerConstraints(
                study_days=StudyDaysRule(
                    count=1,
                    strength=ConstraintStrength.SOFT,
                    weight=3,
                )
            ),
        )
        self.assertEqual(study_days.solutions[0].selected_sections[0][1], "one-day")

        relation = solve(
            timetable(
                course("A", section("A", "A1", scheduled(Weekday.MONDAY))),
                course(
                    "B",
                    section("B", "shared", scheduled(Weekday.MONDAY, 2)),
                    section("B", "separate", scheduled(Weekday.TUESDAY)),
                ),
            ),
            ["A", "B"],
            OptimizerConstraints(
                course_day_relations=[
                    CourseDayRelationRule(
                        course_a_id="A",
                        course_b_id="B",
                        relation=DayRelation.DIFFERENT_DAYS,
                        strength=ConstraintStrength.SOFT,
                        weight=2,
                    )
                ]
            ),
        )
        self.assertEqual(relation.solutions[0].selected_sections[1][1], "separate")

    def test_daily_load_is_inclusive_and_minimum_only_applies_to_active_days(self):
        data = timetable(
            course(
                "A",
                section("A", "short", scheduled(Weekday.MONDAY, 1, 2)),
                section("A", "long", scheduled(Weekday.MONDAY, 1, 3)),
            )
        )
        result = solve(
            data,
            ["A"],
            OptimizerConstraints(
                daily_load=DailyLoadLimit(
                    unit=ConstraintTimeUnit.PERIOD,
                    maximum=2,
                )
            ),
        )
        self.assertEqual(result.status, "OPTIMAL")
        self.assertEqual(result.solutions[0].selected_sections[0][1], "short")

        empty_day = solve(
            timetable(course("A", section("A", "unknown"))),
            ["A"],
            OptimizerConstraints(
                daily_load=DailyLoadLimit(
                    unit=ConstraintTimeUnit.PERIOD,
                    minimum=2,
                )
            ),
        )
        self.assertEqual(empty_day.status, "OPTIMAL")

        active_day_too_light = solve(
            timetable(
                course("A", section("A", "A1", scheduled(Weekday.MONDAY)))
            ),
            ["A"],
            OptimizerConstraints(
                daily_load=DailyLoadLimit(
                    unit=ConstraintTimeUnit.PERIOD,
                    minimum=2,
                )
            ),
        )
        self.assertEqual(active_day_too_light.status, "INFEASIBLE")

    def test_daily_load_rejects_minimum_above_maximum(self):
        with self.assertRaises(ValueError):
            DailyLoadLimit(
                unit=ConstraintTimeUnit.PERIOD,
                minimum=4,
                maximum=3,
            )

    def test_daily_load_unit_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Daily load unit"):
            build_cp_model(
                timetable(course("A", section("A", "A1", scheduled(Weekday.MONDAY)))),
                ["A"],
                OptimizerConstraints(
                    daily_load=DailyLoadLimit(
                        unit=ConstraintTimeUnit.CA,
                        maximum=3,
                    )
                ),
            )

    def test_fixed_section_selects_exact_class_and_unknown_class_is_rejected(self):
        data = timetable(
            course(
                "A",
                section("A", "A1", scheduled(Weekday.MONDAY)),
                section("A", "A2", scheduled(Weekday.TUESDAY)),
            )
        )
        result = solve(
            data,
            ["A"],
            OptimizerConstraints(
                fixed_sections=[FixedSectionRule(course_id="A", section_id="A2")]
            ),
        )
        self.assertEqual(result.solutions[0].selected_sections[0][1], "A2")
        with self.assertRaisesRegex(ValueError, "Unknown section"):
            build_cp_model(
                data,
                ["A"],
                OptimizerConstraints(
                    fixed_sections=[FixedSectionRule(course_id="A", section_id="missing")]
                ),
            )

        conflicting_fixed_sections = solve(
            data,
            ["A"],
            OptimizerConstraints(
                fixed_sections=[
                    FixedSectionRule(course_id="A", section_id="A1"),
                    FixedSectionRule(course_id="A", section_id="A2"),
                ]
            ),
        )
        self.assertEqual(conflicting_fixed_sections.status, "INFEASIBLE")

    def test_course_day_relations_and_incomplete_schedule_warning(self):
        data = timetable(
            course("A", section("A", "A1", scheduled(Weekday.MONDAY))),
            course(
                "B",
                section("B", "B1", scheduled(Weekday.MONDAY, 2)),
                section("B", "B2", scheduled(Weekday.TUESDAY)),
            ),
        )
        shared = solve(
            data,
            ["A", "B"],
            OptimizerConstraints(
                course_day_relations=[
                    CourseDayRelationRule(
                        course_a_id="A",
                        course_b_id="B",
                        relation=DayRelation.SHARE_DAY,
                        strength=ConstraintStrength.HARD,
                    )
                ]
            ),
        )
        self.assertEqual(shared.solutions[0].selected_sections[1][1], "B1")

        separate = solve(
            data,
            ["A", "B"],
            OptimizerConstraints(
                course_day_relations=[
                    CourseDayRelationRule(
                        course_a_id="A",
                        course_b_id="B",
                        relation=DayRelation.DIFFERENT_DAYS,
                        strength=ConstraintStrength.HARD,
                    )
                ]
            ),
        )
        self.assertEqual(separate.solutions[0].selected_sections[1][1], "B2")

        incomplete_data = timetable(
            course("A", section("A", "A1", scheduled(Weekday.MONDAY), unknown_meeting())),
            course("B", section("B", "B1", scheduled(Weekday.TUESDAY))),
        )
        for relation in (DayRelation.SHARE_DAY, DayRelation.DIFFERENT_DAYS):
            incomplete = solve(
                incomplete_data,
                ["A", "B"],
                OptimizerConstraints(
                    course_day_relations=[
                        CourseDayRelationRule(
                            course_a_id="A",
                            course_b_id="B",
                            relation=relation,
                            strength=ConstraintStrength.HARD,
                        )
                    ]
                ),
            )
            self.assertEqual(incomplete.status, "OPTIMAL")
            self.assertTrue(
                any(
                    "Không đủ dữ liệu ngày học" in warning
                    for warning in incomplete.solutions[0].warnings
                )
            )

    def test_relation_must_reference_different_selected_courses(self):
        with self.assertRaises(ValueError):
            CourseDayRelationRule(
                course_a_id="A",
                course_b_id="A",
                relation=DayRelation.SHARE_DAY,
                strength=ConstraintStrength.HARD,
            )

    def test_conflicting_day_relation_is_infeasible(self):
        result = solve(
            timetable(
                course("A", section("A", "A1", scheduled(Weekday.MONDAY))),
                course("B", section("B", "B1", scheduled(Weekday.MONDAY, 2))),
            ),
            ["A", "B"],
            OptimizerConstraints(
                course_day_relations=[
                    CourseDayRelationRule(
                        course_a_id="A",
                        course_b_id="B",
                        relation=DayRelation.DIFFERENT_DAYS,
                        strength=ConstraintStrength.HARD,
                    )
                ]
            ),
        )
        self.assertEqual(result.status, "INFEASIBLE")

    def test_optimize_api_returns_clear_infeasible_message(self):
        response = optimize_timetable(
            OptimizeRequest(
                timetable=timetable(
                    course("A", section("A", "A1", scheduled(Weekday.MONDAY)))
                ),
                course_ids=["A"],
                constraints=OptimizerConstraints(
                    study_days=StudyDaysRule(
                        count=2,
                        strength=ConstraintStrength.HARD,
                    )
                ),
            )
        )
        self.assertEqual(response.status, "INFEASIBLE")
        self.assertEqual(response.schedules, [])
        self.assertIn("ràng buộc bắt buộc", response.message or "")

    def test_preference_parser_validates_lecturer_sections_and_relation_data(self):
        response = {
            "status": "ok",
            "constraints": {
                "per_course_lecturer": [
                    {
                        "course_id": "A",
                        "lecturer": "dr. lan",
                        "mode": "prefer",
                        "strength": "hard",
                    },
                    {
                        "course_id": "A",
                        "lecturer": "Dr. Not Listed",
                        "mode": "avoid",
                        "strength": "hard",
                    },
                ],
                "fixed_sections": [
                    {"course_id": "A", "section_id": "NOT-A-CLASS"}
                ],
                "course_day_relations": [
                    {
                        "course_a_id": "A",
                        "course_b_id": "B",
                        "relation": "share_day",
                        "strength": "hard",
                    }
                ],
            },
            "issues": [],
        }
        selected_courses = [
            SelectedCourse(
                course_id="A",
                course_name="Course A",
                sections=[
                    SelectedSection(
                        section_id="A1",
                        lecturer="Dr. Lan",
                        confirmed_days=[ConstraintWeekday.MONDAY],
                        schedule_complete=True,
                    )
                ],
            ),
            SelectedCourse(
                course_id="B",
                course_name="Course B",
                sections=[
                    SelectedSection(
                        section_id="B1",
                        confirmed_days=[ConstraintWeekday.TUESDAY],
                        schedule_complete=False,
                    )
                ],
            ),
        ]
        result = asyncio.run(
            parse_preferences(
                "Học với giảng viên Lan và hai môn học chung ngày",
                selected_courses,
                llm_client=FakeLLM(response),
            )
        )
        self.assertEqual(len(result.constraints.per_course_lecturer), 1)
        self.assertEqual(result.constraints.per_course_lecturer[0].lecturer, "dr. lan")
        self.assertEqual(result.constraints.fixed_sections, [])
        self.assertEqual(len(result.constraints.course_day_relations), 1)
        self.assertEqual(result.status.value, "needs_clarification")
        codes = {issue.code.value for issue in result.issues}
        self.assertIn("UNKNOWN_LECTURER", codes)
        self.assertIn("UNKNOWN_SECTION", codes)
        self.assertIn("MISSING_SCHEDULE_DATA", codes)

    def test_parser_reports_impossible_study_days_and_load_unit_mismatch(self):
        response = {
            "status": "ok",
            "constraints": {
                "study_days": {"count": 2, "strength": "hard"},
                "daily_load": {"unit": "period", "maximum": 3},
            },
            "issues": [],
        }
        result = asyncio.run(
            parse_preferences(
                "Học đúng 2 ngày và tối đa 3 tiết mỗi ngày",
                [
                    SelectedCourse(
                        course_id="A",
                        course_name="Course A",
                        time_unit="ca",
                        sections=[
                            SelectedSection(
                                section_id="A1",
                                confirmed_days=[ConstraintWeekday.MONDAY],
                                schedule_complete=True,
                            )
                        ],
                    )
                ],
                llm_client=FakeLLM(response),
            )
        )
        self.assertIsNone(result.constraints.study_days)
        self.assertIsNone(result.constraints.daily_load)
        self.assertEqual(
            {issue.code.value for issue in result.issues},
            {"OUT_OF_RANGE", "UNIT_MISMATCH"},
        )


if __name__ == "__main__":
    unittest.main()
