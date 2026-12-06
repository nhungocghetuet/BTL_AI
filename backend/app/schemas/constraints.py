from enum import Enum

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Weekday(str, Enum):
    MONDAY = "MONDAY"
    TUESDAY = "TUESDAY"
    WEDNESDAY = "WEDNESDAY"
    THURSDAY = "THURSDAY"
    FRIDAY = "FRIDAY"
    SATURDAY = "SATURDAY"
    SUNDAY = "SUNDAY"


class TimeUnit(str, Enum):
    PERIOD = "period"
    CA = "ca"


class PreferenceMode(str, Enum):
    PREFER = "prefer"
    AVOID = "avoid"


class ConstraintStrength(str, Enum):
    HARD = "hard"
    SOFT = "soft"


class CountOperator(str, Enum):
    EXACTLY = "exactly"
    AT_MOST = "at_most"
    AT_LEAST = "at_least"


class DayRelation(str, Enum):
    SHARE_DAY = "share_day"
    DIFFERENT_DAYS = "different_days"


class DayRelationMode(str, Enum):
    SAME_DAY = "same_day"
    DIFFERENT_DAY = "different_day"


class IssueCode(str, Enum):
    AMBIGUOUS = "AMBIGUOUS"
    UNSUPPORTED = "UNSUPPORTED"
    HARD_NOT_SUPPORTED = "HARD_NOT_SUPPORTED"
    UNIT_MISMATCH = "UNIT_MISMATCH"
    OUT_OF_RANGE = "OUT_OF_RANGE"
    UNKNOWN_COURSE = "UNKNOWN_COURSE"
    UNKNOWN_SECTION = "UNKNOWN_SECTION"
    UNKNOWN_LECTURER = "UNKNOWN_LECTURER"
    MISSING_LECTURER_DATA = "MISSING_LECTURER_DATA"
    MISSING_SCHEDULE_DATA = "MISSING_SCHEDULE_DATA"


class TimeRange(StrictModel):
    """Inclusive range in the unit used by the uploaded timetable."""

    unit: TimeUnit
    start: int = Field(ge=1)
    end: int = Field(ge=1)

    @model_validator(mode="after")
    def validate_order(self) -> "TimeRange":
        if self.start > self.end:
            raise ValueError("start must be less than or equal to end")
        return self


class TimeTarget(StrictModel):
    days: list[Weekday] = Field(default_factory=list)
    time_range: TimeRange | None = None

    @model_validator(mode="after")
    def require_target(self) -> "TimeTarget":
        if not self.days and self.time_range is None:
            raise ValueError("A time target must specify a day or time range")
        return self


class WeightedDayOff(StrictModel):
    day: Weekday
    weight: int = Field(default=3, ge=1, le=5)


class HardTimeRule(StrictModel):
    """A required or forbidden global day/time target."""

    mode: PreferenceMode
    target: TimeTarget

class WeightedTimeAvoidance(StrictModel):
    target: TimeTarget
    weight: int = Field(default=3, ge=1, le=5)

    @model_validator(mode="after")
    def require_time_component(self) -> "WeightedTimeAvoidance":
        if self.target.time_range is None:
            raise ValueError("A time avoidance must specify a time range")
        return self


class CourseTimeRule(StrictModel):
    """A course-specific rule; the parser service must confirm one meeting per week."""

    course_id: str = Field(min_length=1)
    mode: PreferenceMode
    strength: ConstraintStrength
    target: TimeTarget
    weight: int | None = Field(default=None, ge=1, le=5)

    @model_validator(mode="after")
    def validate_weight(self) -> "CourseTimeRule":
        if self.strength is ConstraintStrength.SOFT and self.weight is None:
            raise ValueError("A soft course rule requires a weight")
        if self.strength is ConstraintStrength.HARD and self.weight is not None:
            raise ValueError("A hard course rule must not have a weight")
        return self


class CourseLecturerRule(StrictModel):
    course_id: str = Field(min_length=1)
    lecturer: str = Field(min_length=1)
    mode: PreferenceMode
    strength: ConstraintStrength
    weight: int | None = Field(default=None, ge=1, le=5)

    @model_validator(mode="after")
    def validate_weight(self) -> "CourseLecturerRule":
        self.lecturer = " ".join(self.lecturer.split())
        if not self.lecturer:
            raise ValueError("lecturer must not be blank")
        if self.strength is ConstraintStrength.SOFT and self.weight is None:
            raise ValueError("A soft lecturer rule requires a weight")
        if self.strength is ConstraintStrength.HARD and self.weight is not None:
            raise ValueError("A hard lecturer rule must not have a weight")
        return self


class LecturerRule(StrictModel):
    course_id: str = Field(min_length=1)
    lecturer: str = Field(min_length=1)
    mode: PreferenceMode
    strength: ConstraintStrength
    weight: int | None = Field(default=None, ge=1, le=5)

    @model_validator(mode="after")
    def validate_weight(self) -> "LecturerRule":
        self.course_id = self.course_id.strip()
        self.lecturer = " ".join(self.lecturer.split())
        if not self.course_id:
            raise ValueError("course_id must not be blank")
        if not self.lecturer:
            raise ValueError("lecturer must not be blank")
        if self.strength is ConstraintStrength.SOFT and self.weight is None:
            raise ValueError("A soft lecturer rule requires a weight")
        if self.strength is ConstraintStrength.HARD and self.weight is not None:
            raise ValueError("A hard lecturer rule must not have a weight")
        return self


class DaysCountRule(StrictModel):
    """Set min_days=max_days to require an exact number of active weekdays."""

    min_days: int | None = Field(default=None, ge=0, le=7)
    max_days: int | None = Field(default=None, ge=0, le=7)
    strength: ConstraintStrength
    weight: int | None = Field(default=None, ge=1, le=5)

    @model_validator(mode="after")
    def validate_bounds(self) -> "DaysCountRule":
        if self.min_days is None and self.max_days is None:
            raise ValueError("At least one day-count bound is required")
        if (
            self.min_days is not None
            and self.max_days is not None
            and self.min_days > self.max_days
        ):
            raise ValueError("min_days must not exceed max_days")
        if self.strength is ConstraintStrength.SOFT and self.weight is None:
            raise ValueError("A soft day-count rule requires a weight")
        if self.strength is ConstraintStrength.HARD and self.weight is not None:
            raise ValueError("A hard day-count rule must not have a weight")
        return self


class FixedSectionRule(StrictModel):
    course_id: str = Field(min_length=1)
    section_id: str = Field(min_length=1)
    strength: ConstraintStrength = ConstraintStrength.HARD
    weight: int | None = Field(default=None, ge=1, le=5)

    @model_validator(mode="after")
    def validate_weight(self) -> "FixedSectionRule":
        if self.strength is ConstraintStrength.SOFT and self.weight is None:
            raise ValueError("A soft fixed-section rule requires a weight")
        if self.strength is ConstraintStrength.HARD and self.weight is not None:
            raise ValueError("A hard fixed-section rule must not have a weight")
        return self


class PinSectionRule(StrictModel):
    course_id: str = Field(min_length=1)
    section_id: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_identifiers(self) -> "PinSectionRule":
        self.course_id = self.course_id.strip()
        self.section_id = self.section_id.strip()
        if not self.course_id or not self.section_id:
            raise ValueError("course_id and section_id must not be blank")
        return self


class StudyDaysRule(StrictModel):
    count: int = Field(ge=1, le=7)
    operator: CountOperator = CountOperator.EXACTLY
    strength: ConstraintStrength
    weight: int | None = Field(default=None, ge=1, le=5)

    @model_validator(mode="after")
    def validate_weight(self) -> "StudyDaysRule":
        if self.strength is ConstraintStrength.SOFT and self.weight is None:
            raise ValueError("A soft study-days rule requires a weight")
        if self.strength is ConstraintStrength.HARD and self.weight is not None:
            raise ValueError("A hard study-days rule must not have a weight")
        return self


class DailyLoadLimit(StrictModel):
    """Daily bounds count inclusive periods/ca; minimum applies to active days only."""

    unit: TimeUnit
    min_per_day: int | None = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("min_per_day", "minimum"),
    )
    max_per_day: int | None = Field(
        default=None,
        ge=1,
        validation_alias=AliasChoices("max_per_day", "maximum"),
    )
    strength: ConstraintStrength = ConstraintStrength.HARD
    weight: int | None = Field(default=None, ge=1, le=5)

    @model_validator(mode="after")
    def validate_limits(self) -> "DailyLoadLimit":
        if self.min_per_day is None and self.max_per_day is None:
            raise ValueError("At least one daily load limit is required")
        if (
            self.min_per_day is not None
            and self.max_per_day is not None
            and self.min_per_day > self.max_per_day
        ):
            raise ValueError("minimum daily load must not exceed maximum")
        if self.strength is ConstraintStrength.SOFT and self.weight is None:
            raise ValueError("A soft daily load rule requires a weight")
        if self.strength is ConstraintStrength.HARD and self.weight is not None:
            raise ValueError("A hard daily load rule must not have a weight")
        return self

    @property
    def minimum(self) -> int | None:
        return self.min_per_day

    @property
    def maximum(self) -> int | None:
        return self.max_per_day


class DayRelationsRule(StrictModel):
    """same_day means all courses have at least one confirmed meeting on a
    common weekday; each course may also meet on other weekdays. different_day
    means no weekday may contain confirmed meetings for two participating courses.
    """

    courses: list[str] = Field(min_length=2)
    relation: DayRelationMode
    strength: ConstraintStrength
    weight: int | None = Field(default=None, ge=1, le=5)

    @model_validator(mode="after")
    def validate_courses_and_weight(self) -> "DayRelationsRule":
        self.courses = [course_id.strip() for course_id in self.courses]
        if any(not course_id for course_id in self.courses):
            raise ValueError("course IDs must not be blank")
        if len(set(self.courses)) != len(self.courses):
            raise ValueError("day relation course IDs must be unique")
        if self.strength is ConstraintStrength.SOFT and self.weight is None:
            raise ValueError("A soft day relation requires a weight")
        if self.strength is ConstraintStrength.HARD and self.weight is not None:
            raise ValueError("A hard day relation must not have a weight")
        return self


class CourseDayRelationRule(StrictModel):
    course_a_id: str = Field(min_length=1)
    course_b_id: str = Field(min_length=1)
    relation: DayRelation
    strength: ConstraintStrength
    weight: int | None = Field(default=None, ge=1, le=5)

    @model_validator(mode="after")
    def validate_relation(self) -> "CourseDayRelationRule":
        if self.course_a_id == self.course_b_id:
            raise ValueError("A day relation must reference two different courses")
        if self.strength is ConstraintStrength.SOFT and self.weight is None:
            raise ValueError("A soft day relation requires a weight")
        if self.strength is ConstraintStrength.HARD and self.weight is not None:
            raise ValueError("A hard day relation must not have a weight")
        return self


class ObjectiveWeights(StrictModel):
    compact_days: int = Field(default=0, ge=0, le=5)
    avoid_gaps: int = Field(default=0, ge=0, le=5)


class OptimizerConstraints(StrictModel):
    """User preferences that map directly to CP-SAT constraints or objective terms."""

    hard_days_off: list[Weekday] = Field(default_factory=list)
    hard_time_rules: list[HardTimeRule] = Field(default_factory=list)
    soft_days_off: list[WeightedDayOff] = Field(default_factory=list)
    avoid_times: list[WeightedTimeAvoidance] = Field(default_factory=list)
    per_course: list[CourseTimeRule] = Field(default_factory=list)
    lecturer_rules: list[LecturerRule] = Field(default_factory=list)
    days_count: DaysCountRule | None = None
    pin_sections: list[PinSectionRule] = Field(default_factory=list)
    day_relations: list[DayRelationsRule] = Field(default_factory=list)
    per_course_lecturer: list[CourseLecturerRule] = Field(default_factory=list)
    fixed_sections: list[FixedSectionRule] = Field(default_factory=list)
    study_days: StudyDaysRule | None = None
    daily_load: DailyLoadLimit | None = None
    course_day_relations: list[CourseDayRelationRule] = Field(default_factory=list)
    weights: ObjectiveWeights = Field(default_factory=ObjectiveWeights)


class PreferenceIssue(StrictModel):
    code: IssueCode
    message: str = Field(min_length=1)
    source_text: str = ""


class ParseStatus(str, Enum):
    OK = "ok"
    NEEDS_CLARIFICATION = "needs_clarification"


class PreferenceParseResult(StrictModel):
    status: ParseStatus
    constraints: OptimizerConstraints = Field(default_factory=OptimizerConstraints)
    issues: list[PreferenceIssue] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_status(self) -> "PreferenceParseResult":
        has_issues = bool(self.issues)
        needs_clarification = self.status is ParseStatus.NEEDS_CLARIFICATION
        if has_issues != needs_clarification:
            raise ValueError(
                "status must be needs_clarification exactly when issues are present"
            )
        return self
