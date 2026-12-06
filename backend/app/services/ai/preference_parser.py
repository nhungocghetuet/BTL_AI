import copy
import re
import unicodedata
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from app.schemas.constraints import (
    ConstraintStrength,
    IssueCode,
    ParseStatus,
    PreferenceIssue,
    PreferenceParseResult,
    Weekday,
)
from app.services.ai.llm_client import LLMClient, LLMResponseError
from app.services.ai.prompts import SYSTEM_PROMPT, build_user_prompt
from app.services.optimizer.model import normalized_lecturer_name


class SelectedSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section_id: str = Field(min_length=1)
    lecturer: str | None = None
    confirmed_days: list[Weekday] = Field(default_factory=list)
    schedule_complete: bool = False

    @field_validator("section_id")
    @classmethod
    def strip_section_id(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("section_id must not be blank")
        return value


class SelectedCourse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str = Field(min_length=1)
    course_name: str = Field(min_length=1)
    weekly_meeting_count: int | None = Field(default=None, ge=1)
    time_unit: Literal["period", "ca", "clock"] | None = None
    sections: list[SelectedSection] = Field(default_factory=list)

    @field_validator("course_id", "course_name")
    @classmethod
    def strip_course_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("course identifiers and names must not be blank")
        return value

    @model_validator(mode="after")
    def require_unique_sections(self) -> "SelectedCourse":
        ids = [section.section_id for section in self.sections]
        if len(ids) != len(set(ids)):
            raise ValueError("selected course sections must have unique section_id values")
        return self


def _normalized_course_name(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split()).casefold()


_WEEKDAY_PATTERN = re.compile(
    r"\b(?:thu\s*([2-7]|hai|ba|tu|nam|sau|bay)|chu\s*nhat|cn)\b"
)
_WEEKDAY_NUMBERS = {
    "2": "MONDAY",
    "hai": "MONDAY",
    "3": "TUESDAY",
    "ba": "TUESDAY",
    "4": "WEDNESDAY",
    "tu": "WEDNESDAY",
    "5": "THURSDAY",
    "nam": "THURSDAY",
    "6": "FRIDAY",
    "sau": "FRIDAY",
    "7": "SATURDAY",
    "bay": "SATURDAY",
}


def _explicit_weekdays(text: str) -> list[str]:
    normalized = normalized_lecturer_name(text)
    days = []
    for match in _WEEKDAY_PATTERN.finditer(normalized):
        token = match.group(1)
        day = (
            _WEEKDAY_NUMBERS[token]
            if token is not None
            else "SUNDAY"
        )
        if day not in days:
            days.append(day)
    return days


def _request_clauses(text: str) -> list[str]:
    return [
        normalized_lecturer_name(clause)
        for clause in re.split(r"[,;.!?\n]+", text)
        if clause.strip()
    ]


def _reconcile_explicit_weekdays(
    text: str,
    selected_courses: list[SelectedCourse],
    raw_result: dict,
) -> dict:
    """Prefer literal weekday mentions in the request over a shifted LLM weekday."""
    result = copy.deepcopy(raw_result)
    constraints = result.get("constraints")
    if not isinstance(constraints, dict):
        return result

    clauses = _request_clauses(text)
    hard_day_offs: list[str] = []
    soft_day_offs: list[str] = []
    for clause in clauses:
        days = _explicit_weekdays(clause)
        if not days or re.search(r"\b(?:ca|tiet|period)\b", clause):
            continue
        if re.search(r"\bkhong hoc\b", clause):
            hard_day_offs.extend(days)
        elif re.search(r"\b(?:uu tien|neu duoc|tranh|han che|khong muon)\b", clause):
            soft_day_offs.extend(days)
        elif re.search(r"\bnghi\b", clause):
            hard_day_offs.extend(days)

    if hard_day_offs:
        constraints["hard_days_off"] = list(dict.fromkeys(hard_day_offs))
    if soft_day_offs:
        existing_soft_rules = constraints.get("soft_days_off", [])
        weights = [
            rule.get("weight", 3)
            for rule in existing_soft_rules
            if isinstance(rule, dict)
        ]
        constraints["soft_days_off"] = [
            {
                "day": day,
                "weight": weights[index] if index < len(weights) else 3,
            }
            for index, day in enumerate(dict.fromkeys(soft_day_offs))
        ]

    course_clauses: dict[str, list[list[str]]] = {}
    for course in selected_courses:
        normalized_names = [
            normalized_lecturer_name(course.course_name),
            normalized_lecturer_name(course.course_id),
        ]
        matching = [
            _explicit_weekdays(clause)
            for clause in clauses
            if any(name and name in clause for name in normalized_names)
            and _explicit_weekdays(clause)
        ]
        if len(matching) == 1:
            course_clauses[course.course_id] = matching

    for rule in constraints.get("per_course", []):
        if not isinstance(rule, dict):
            continue
        matching = course_clauses.get(rule.get("course_id"))
        target = rule.get("target")
        if matching and isinstance(target, dict):
            target["days"] = matching[0]

    return result


def _sanitize_constraint_invariants(raw_result: dict) -> dict:
    result = copy.deepcopy(raw_result)
    constraints = result.get("constraints")
    if not isinstance(constraints, dict):
        return result

    issues = result.setdefault("issues", [])
    if not isinstance(issues, list):
        return result

    def add_issue(code: str, message: str, source_text: str) -> None:
        if not any(
            isinstance(issue, dict)
            and issue.get("code") == code
            and issue.get("source_text") == source_text
            for issue in issues
        ):
            issues.append(
                {"code": code, "message": message, "source_text": source_text}
            )

    days_count = constraints.get("days_count")
    if (
        isinstance(days_count, dict)
        and isinstance(days_count.get("min_days"), int)
        and isinstance(days_count.get("max_days"), int)
        and days_count["min_days"] > days_count["max_days"]
    ):
        source_text = (
            f"min_days={days_count['min_days']}, max_days={days_count['max_days']}"
        )
        constraints["days_count"] = None
        add_issue(
            "OUT_OF_RANGE",
            "Số ngày tối thiểu không thể lớn hơn số ngày tối đa.",
            source_text,
        )

    raw_relations = constraints.get("day_relations", [])
    if isinstance(raw_relations, list):
        valid_relations = []
        for relation in raw_relations:
            courses = relation.get("courses") if isinstance(relation, dict) else None
            if (
                isinstance(courses, list)
                and len(courses) >= 2
                and all(isinstance(course_id, str) and course_id.strip() for course_id in courses)
                and len({course_id.strip() for course_id in courses}) == len(courses)
            ):
                valid_relations.append(relation)
                continue
            source_text = (
                ", ".join(str(course_id) for course_id in courses)
                if isinstance(courses, list)
                else ""
            )
            add_issue(
                "AMBIGUOUS",
                "Quan hệ ngày cần ít nhất hai mã môn khác nhau.",
                source_text,
            )
        constraints["day_relations"] = valid_relations

    if issues:
        result["status"] = ParseStatus.NEEDS_CLARIFICATION.value
    return result


async def parse_preferences(
    text: str,
    selected_courses: list[SelectedCourse],
    *,
    llm_client: LLMClient,
) -> PreferenceParseResult:
    schema = PreferenceParseResult.model_json_schema()
    normalized_text = normalized_lecturer_name(text)
    prompt_courses = []
    for course in selected_courses:
        section_ids = [
            section.section_id
            for section in course.sections
            if normalized_lecturer_name(section.section_id) in normalized_text
        ]
        lecturers = []
        for section in course.sections:
            if not section.lecturer or not section.lecturer.strip():
                continue
            lecturer = section.lecturer.strip()
            name_parts = normalized_lecturer_name(lecturer).split()
            if not name_parts:
                continue
            if any(
                re.search(rf"(?<!\w){re.escape(part)}(?!\w)", normalized_text)
                for part in {name_parts[0], name_parts[-1]}
            ) and lecturer not in lecturers:
                lecturers.append(lecturer)
        prompt_courses.append(
            {
                "course_id": course.course_id,
                "course_name": course.course_name,
                "time_unit": course.time_unit,
                "section_ids": section_ids,
                "lecturers": lecturers,
            }
        )
    user_prompt = build_user_prompt(
        text,
        prompt_courses,
        schema,
    )
    raw_result = await llm_client.complete_json(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
    )
    raw_result = _reconcile_explicit_weekdays(text, selected_courses, raw_result)

    try:
        result = PreferenceParseResult.model_validate(
            _sanitize_constraint_invariants(raw_result)
        )
    except ValidationError as exc:
        raise LLMResponseError(
            "LLM output did not match the preference schema"
        ) from exc

    courses_by_id = {course.course_id: course for course in selected_courses}
    valid_rules = []
    issues = list(result.issues)

    def add_issue(code: IssueCode, message: str, source_text: str) -> None:
        if any(
            issue.code is code and issue.source_text == source_text
            for issue in issues
        ):
            return
        issues.append(
            PreferenceIssue(code=code, message=message, source_text=source_text)
        )

    timetable_units = {course.time_unit for course in selected_courses}

    def time_unit_matches(rule_unit: str) -> bool:
        return (
            len(timetable_units) == 1
            and None not in timetable_units
            and timetable_units == {rule_unit}
        )

    def validate_time_rules(rules: list, field_name: str) -> list:
        valid = []
        for rule in rules:
            time_range = rule.target.time_range
            if time_range is None or time_unit_matches(time_range.unit.value):
                valid.append(rule)
                continue
            add_issue(
                IssueCode.UNIT_MISMATCH,
                "Đơn vị thời gian trong yêu cầu phải khớp đơn vị của thời khóa biểu "
                "(ca hoặc tiết).",
                time_range.unit.value,
            )
        setattr(result.constraints, field_name, valid)
        return valid

    validate_time_rules(result.constraints.hard_time_rules, "hard_time_rules")
    validate_time_rules(result.constraints.avoid_times, "avoid_times")
    validate_time_rules(result.constraints.per_course, "per_course")

    duplicate_course_names: dict[str, list[SelectedCourse]] = {}
    for course in selected_courses:
        duplicate_course_names.setdefault(
            _normalized_course_name(course.course_name), []
        ).append(course)

    def validated_course(course_id: str) -> SelectedCourse | None:
        course = courses_by_id.get(course_id)
        if course is None:
            add_issue(
                IssueCode.UNKNOWN_COURSE,
                f"Không tìm thấy môn học có mã {course_id}.",
                course_id,
            )
            return None
        duplicates = duplicate_course_names[_normalized_course_name(course.course_name)]
        if len(duplicates) > 1 and not re.search(
            rf"(?<!\w){re.escape(course.course_id)}(?!\w)",
            text,
            flags=re.IGNORECASE,
        ):
            add_issue(
                IssueCode.AMBIGUOUS,
                f"Tên môn '{course.course_name}' khớp nhiều môn; hãy nêu mã môn.",
                course.course_name,
            )
            return None
        return course

    for rule in result.constraints.per_course:
        if validated_course(rule.course_id) is not None:
            valid_rules.append(rule)
    result.constraints.per_course = valid_rules

    valid_lecturer_rules = []
    for rule in result.constraints.lecturer_rules:
        if rule.course_id == "*":
            referenced_courses = selected_courses
        else:
            course = validated_course(rule.course_id)
            if course is None:
                continue
            referenced_courses = [course]

        lecturer_names: set[str] = set()
        for course in referenced_courses:
            for section in course.sections:
                if not section.lecturer or not section.lecturer.strip():
                    continue
                lecturer_names.add(normalized_lecturer_name(section.lecturer))

        requested = normalized_lecturer_name(rule.lecturer)
        if requested not in lecturer_names:
            code = (
                IssueCode.MISSING_LECTURER_DATA
                if not lecturer_names
                else IssueCode.UNKNOWN_LECTURER
            )
            add_issue(
                code,
                (
                    "Không có dữ liệu giảng viên để kiểm tra yêu cầu."
                    if not lecturer_names
                    else f"Không tìm thấy giảng viên '{rule.lecturer}' khớp tên "
                    "sau khi chuẩn hóa."
                ),
                rule.lecturer,
            )
            continue
        valid_lecturer_rules.append(rule)
    result.constraints.lecturer_rules = valid_lecturer_rules

    valid_pins = []
    for rule in result.constraints.pin_sections:
        course = validated_course(rule.course_id)
        if course is None:
            continue
        if not any(section.section_id == rule.section_id for section in course.sections):
            add_issue(
                IssueCode.UNKNOWN_SECTION,
                f"Không tìm thấy lớp '{rule.section_id}' thuộc môn {course.course_name}.",
                rule.section_id,
            )
            continue
        valid_pins.append(rule)
    result.constraints.pin_sections = valid_pins

    valid_day_relations = []
    for rule in result.constraints.day_relations:
        courses = [validated_course(course_id) for course_id in rule.courses]
        if any(course is None for course in courses):
            continue
        valid_day_relations.append(rule)
    result.constraints.day_relations = valid_day_relations

    valid_lecturer_rules = []
    for rule in result.constraints.per_course_lecturer:
        course = validated_course(rule.course_id)
        if course is None:
            continue
        lecturers = {
            normalized_lecturer_name(section.lecturer): section.lecturer
            for section in course.sections
            if section.lecturer and section.lecturer.strip()
        }
        if not lecturers:
            add_issue(
                IssueCode.MISSING_LECTURER_DATA,
                f"Môn {course.course_name} không có dữ liệu giảng viên; "
                "yêu cầu chưa được áp dụng.",
                rule.lecturer,
            )
            continue
        if normalized_lecturer_name(rule.lecturer) not in lecturers:
            add_issue(
                IssueCode.UNKNOWN_LECTURER,
                f"Không tìm thấy giảng viên '{rule.lecturer}' khớp tên chính xác "
                f"trong môn {course.course_name}; yêu cầu chưa được áp dụng.",
                rule.lecturer,
            )
            continue
        valid_lecturer_rules.append(rule)
        if any(
            not section.lecturer or not section.lecturer.strip()
            for section in course.sections
        ):
            add_issue(
                IssueCode.MISSING_LECTURER_DATA,
                f"Một số lớp của môn {course.course_name} thiếu dữ liệu giảng viên; "
                "yêu cầu chỉ được kiểm tra trên lớp có thông tin.",
                rule.lecturer,
            )
    result.constraints.per_course_lecturer = valid_lecturer_rules

    valid_fixed_sections = []
    for rule in result.constraints.fixed_sections:
        course = validated_course(rule.course_id)
        if course is None:
            continue
        if not any(section.section_id == rule.section_id for section in course.sections):
            add_issue(
                IssueCode.UNKNOWN_SECTION,
                f"Không tìm thấy lớp '{rule.section_id}' của môn {course.course_name}.",
                rule.section_id,
            )
            continue
        valid_fixed_sections.append(rule)
    result.constraints.fixed_sections = valid_fixed_sections

    valid_relations = []
    for rule in result.constraints.course_day_relations:
        first = validated_course(rule.course_a_id)
        second = validated_course(rule.course_b_id)
        if first is None or second is None:
            continue
        valid_relations.append(rule)
        if any(
            not section.schedule_complete
            for course in (first, second)
            for section in course.sections
        ):
            add_issue(
                IssueCode.MISSING_SCHEDULE_DATA,
                f"Một số lớp của {first.course_name} hoặc {second.course_name} "
                "thiếu ngày học đã xác nhận; quan hệ ngày có thể chưa xác minh.",
                f"{rule.course_a_id}/{rule.course_b_id}",
            )
    result.constraints.course_day_relations = valid_relations

    study_days = result.constraints.study_days
    if study_days is not None and study_days.strength is ConstraintStrength.HARD:
        possible_days = {
            day
            for course in selected_courses
            for section in course.sections
            for day in section.confirmed_days
        }
        impossible = (
            study_days.count > len(possible_days)
            and study_days.operator.value in {"exactly", "at_least"}
        )
        if impossible:
            add_issue(
                IssueCode.OUT_OF_RANGE,
                f"Không thể thỏa yêu cầu {study_days.operator.value} "
                f"{study_days.count} ngày với dữ liệu lịch hiện có.",
                str(study_days.count),
            )
            result.constraints.study_days = None

    daily_load = result.constraints.daily_load
    if daily_load is not None:
        units = {course.time_unit for course in selected_courses}
        if (
            len(units) != 1
            or None in units
            or "clock" in units
            or daily_load.unit.value not in units
        ):
            add_issue(
                IssueCode.UNIT_MISMATCH,
                "Đơn vị giới hạn tải mỗi ngày phải khớp đơn vị lịch (ca hoặc tiết).",
                daily_load.unit.value,
            )
            result.constraints.daily_load = None

    if issues:
        result.issues = issues
        result.status = ParseStatus.NEEDS_CLARIFICATION

    return result
