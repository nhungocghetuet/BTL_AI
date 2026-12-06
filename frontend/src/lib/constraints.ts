import type {
  Course,
  IssueCode,
  OptimizerConstraints,
  TimeTarget,
  Weekday,
} from '../types'

export const EMPTY_CONSTRAINTS: OptimizerConstraints = {
  hard_days_off: [],
  hard_time_rules: [],
  soft_days_off: [],
  avoid_times: [],
  per_course: [],
  lecturer_rules: [],
  days_count: null,
  pin_sections: [],
  day_relations: [],
  per_course_lecturer: [],
  fixed_sections: [],
  study_days: null,
  daily_load: null,
  course_day_relations: [],
  weights: { compact_days: 0, avoid_gaps: 0 },
}

export const WEEKDAY_LABEL: Record<Weekday, string> = {
  MONDAY: 'Thứ 2',
  TUESDAY: 'Thứ 3',
  WEDNESDAY: 'Thứ 4',
  THURSDAY: 'Thứ 5',
  FRIDAY: 'Thứ 6',
  SATURDAY: 'Thứ 7',
  SUNDAY: 'Chủ nhật',
}

const WEEKDAY_NUM: Record<Weekday, number> = {
  MONDAY: 2,
  TUESDAY: 3,
  WEDNESDAY: 4,
  THURSDAY: 5,
  FRIDAY: 6,
  SATURDAY: 7,
  SUNDAY: 8,
}

/** Đổi 'MONDAY' hoặc 2 về số 2..8. Không hợp lệ → NaN. */
export function dayToNumber(day: number | Weekday): number {
  if (typeof day === 'number') return day
  return WEEKDAY_NUM[day] ?? NaN
}

export function dayLabel(n: number): string {
  return n === 8 ? 'Chủ nhật' : `Thứ ${n}`
}

export const ISSUE_LABEL: Record<IssueCode, string> = {
  AMBIGUOUS: 'Chưa rõ nghĩa',
  UNSUPPORTED: 'Chưa hỗ trợ',
  HARD_NOT_SUPPORTED: 'Không hỗ trợ ràng buộc bắt buộc này',
  UNIT_MISMATCH: 'Sai đơn vị (tiết/ca)',
  OUT_OF_RANGE: 'Ngoài phạm vi',
  UNKNOWN_COURSE: 'Không tìm thấy môn học',
  UNKNOWN_SECTION: 'Không tìm thấy lớp học phần',
  UNKNOWN_LECTURER: 'Không tìm thấy giảng viên',
  MISSING_LECTURER_DATA: 'Thiếu dữ liệu giảng viên',
  MISSING_SCHEDULE_DATA: 'Thiếu dữ liệu lịch học',
}

function describeTarget(t: TimeTarget): string {
  const parts: string[] = []
  if (t.days.length) parts.push(t.days.map((d) => WEEKDAY_LABEL[d] ?? d).join(', '))
  if (t.time_range) {
    const { unit, start, end } = t.time_range
    const noun = unit === 'ca' ? 'ca' : 'tiết'
    parts.push(start === end ? `${noun} ${start}` : `${noun} ${start}–${end}`)
  }
  return parts.join(' · ')
}

export interface Chip {
  id: string
  kind: 'hard' | 'soft'
  label: string
  weight?: number
  /** Trả về bản ràng buộc mới sau khi bỏ chip này. */
  remove: (c: OptimizerConstraints) => OptimizerConstraints
}

/** Biến JSON ràng buộc thành danh sách "chip" để người dùng đọc và xóa từng cái. */
export function buildChips(c: OptimizerConstraints, courses: Course[]): Chip[] {
  const chips: Chip[] = []
  const courseName = (id: string) =>
    courses.find((x) => x.course_code === id)?.course_name ?? id
  const strengthLabel = (strength: 'hard' | 'soft') =>
    strength === 'hard' ? 'bắt buộc' : 'ưu tiên'

  c.hard_days_off.forEach((d, i) =>
    chips.push({
      id: `hdo-${i}`,
      kind: 'hard',
      label: `Không học ${WEEKDAY_LABEL[d] ?? d}`,
      remove: (x) => ({ ...x, hard_days_off: x.hard_days_off.filter((_, j) => j !== i) }),
    }),
  )
  c.hard_time_rules.forEach((r, i) =>
    chips.push({
      id: `htr-${i}`,
      kind: 'hard',
      label: `${r.mode === 'avoid' ? 'Không học' : 'Bắt buộc học'} ${describeTarget(r.target)}`,
      remove: (x) => ({ ...x, hard_time_rules: x.hard_time_rules.filter((_, j) => j !== i) }),
    }),
  )
  c.soft_days_off.forEach((r, i) =>
    chips.push({
      id: `sdo-${i}`,
      kind: 'soft',
      label: `Ưu tiên nghỉ ${WEEKDAY_LABEL[r.day] ?? r.day}`,
      weight: r.weight,
      remove: (x) => ({ ...x, soft_days_off: x.soft_days_off.filter((_, j) => j !== i) }),
    }),
  )
  c.avoid_times.forEach((r, i) =>
    chips.push({
      id: `avt-${i}`,
      kind: 'soft',
      label: `Hạn chế học ${describeTarget(r.target)}`,
      weight: r.weight,
      remove: (x) => ({ ...x, avoid_times: x.avoid_times.filter((_, j) => j !== i) }),
    }),
  )
  c.per_course.forEach((r, i) =>
    chips.push({
      id: `pc-${i}`,
      kind: r.strength,
      label: `${courseName(r.course_id)}: ${r.mode === 'prefer' ? 'ưu tiên' : 'tránh'} ${describeTarget(r.target)}`,
      weight: r.weight ?? undefined,
      remove: (x) => ({ ...x, per_course: x.per_course.filter((_, j) => j !== i) }),
    }),
  )
  c.lecturer_rules.forEach((r, i) => {
    const course = r.course_id === '*' ? 'Mọi môn' : courseName(r.course_id)
    chips.push({
      id: `lr-${i}`,
      kind: r.strength,
      label: `${course}: ${r.mode === 'avoid' ? 'tránh' : 'học với'} ${r.lecturer} (${strengthLabel(r.strength)})`,
      weight: r.weight ?? undefined,
      remove: (x) => ({
        ...x,
        lecturer_rules: x.lecturer_rules.filter((_, j) => j !== i),
      }),
    })
  })
  if (c.days_count)
    chips.push({
      id: 'days-count',
      kind: c.days_count.strength,
      label:
        c.days_count.min_days !== null &&
        c.days_count.min_days === c.days_count.max_days
          ? `Học ${c.days_count.min_days} ngày/tuần (${strengthLabel(c.days_count.strength)})`
          : c.days_count.min_days !== null && c.days_count.max_days !== null
            ? `Học ${c.days_count.min_days}–${c.days_count.max_days} ngày/tuần (${strengthLabel(c.days_count.strength)})`
            : c.days_count.min_days !== null
              ? `Học ít nhất ${c.days_count.min_days} ngày/tuần (${strengthLabel(c.days_count.strength)})`
              : `Học tối đa ${c.days_count.max_days} ngày/tuần (${strengthLabel(c.days_count.strength)})`,
      weight: c.days_count.weight ?? undefined,
      remove: (x) => ({ ...x, days_count: null }),
    })
  c.pin_sections.forEach((r, i) =>
    chips.push({
      id: `pin-${i}`,
      kind: 'hard',
      label: `${courseName(r.course_id)}: giữ lớp ${r.section_id} (bắt buộc)`,
      remove: (x) => ({
        ...x,
        pin_sections: x.pin_sections.filter((_, j) => j !== i),
      }),
    }),
  )
  c.per_course_lecturer.forEach((r, i) =>
    chips.push({
      id: `pcl-${i}`,
      kind: r.strength,
      label: `${courseName(r.course_id)}: ${r.mode === 'prefer' ? 'học với' : 'tránh'} ${r.lecturer}`,
      weight: r.weight ?? undefined,
      remove: (x) => ({
        ...x,
        per_course_lecturer: x.per_course_lecturer.filter((_, j) => j !== i),
      }),
    }),
  )
  c.fixed_sections.forEach((r, i) =>
    chips.push({
      id: `fs-${i}`,
      kind: r.strength,
      label: `${courseName(r.course_id)}: chọn lớp ${r.section_id}`,
      weight: r.weight ?? undefined,
      remove: (x) => ({
        ...x,
        fixed_sections: x.fixed_sections.filter((_, j) => j !== i),
      }),
    }),
  )
  if (c.study_days)
    chips.push({
      id: 'study-days',
      kind: c.study_days.strength,
      label: `Học ${c.study_days.operator === 'exactly' ? 'đúng' : c.study_days.operator === 'at_most' ? 'tối đa' : 'ít nhất'} ${c.study_days.count} ngày`,
      weight: c.study_days.weight ?? undefined,
      remove: (x) => ({ ...x, study_days: null }),
    })
  if (c.daily_load)
    chips.push({
      id: 'daily-load',
      kind: c.daily_load.strength,
      label: `Mỗi ngày ${
        [
          c.daily_load.min_per_day !== null ? `ít nhất ${c.daily_load.min_per_day}` : '',
          c.daily_load.max_per_day !== null ? `tối đa ${c.daily_load.max_per_day}` : '',
        ]
          .filter(Boolean)
          .join(', ')
      } ${c.daily_load.unit === 'ca' ? 'ca' : 'tiết'} (${strengthLabel(c.daily_load.strength)})`,
      weight: c.daily_load.weight ?? undefined,
      remove: (x) => ({ ...x, daily_load: null }),
    })
  c.day_relations.forEach((r, i) =>
    chips.push({
      id: `day-relation-${i}`,
      kind: r.strength,
      label: `${r.courses.map(courseName).join(' và ')}: ${
        r.relation === 'same_day' ? 'cùng ngày' : 'không học chung ngày'
      } (${strengthLabel(r.strength)})`,
      weight: r.weight ?? undefined,
      remove: (x) => ({
        ...x,
        day_relations: x.day_relations.filter((_, j) => j !== i),
      }),
    }),
  )
  c.course_day_relations.forEach((r, i) =>
    chips.push({
      id: `cdr-${i}`,
      kind: r.strength,
      label: `${courseName(r.course_a_id)} và ${courseName(r.course_b_id)}: ${r.relation === 'share_day' ? 'học chung ngày' : 'không học cùng ngày'}`,
      weight: r.weight ?? undefined,
      remove: (x) => ({
        ...x,
        course_day_relations: x.course_day_relations.filter((_, j) => j !== i),
      }),
    }),
  )
  if (c.weights.compact_days > 0)
    chips.push({
      id: 'w-compact',
      kind: 'soft',
      label: 'Học dồn vào ít ngày',
      weight: c.weights.compact_days,
      remove: (x) => ({ ...x, weights: { ...x.weights, compact_days: 0 } }),
    })
  if (c.weights.avoid_gaps > 0)
    chips.push({
      id: 'w-gaps',
      kind: 'soft',
      label: 'Hạn chế tiết trống giữa buổi',
      weight: c.weights.avoid_gaps,
      remove: (x) => ({ ...x, weights: { ...x.weights, avoid_gaps: 0 } }),
    })
  return chips
} 

// ===== Đơn vị thời gian của dữ liệu (tiết hoặc ca) =====
export type DataUnit = 'period' | 'ca'

/** Đơn vị của bảng TKB đang dùng, lấy từ dữ liệu backend trả về (mặc định: tiết). */
/** Đơn vị của bảng TKB: mặc định là ca, chỉ dùng tiết khi dữ liệu nói rõ là tiết. */
export function dataUnit(courses: Course[]): DataUnit {
  return courses.find((c) => c.time_unit)?.time_unit === 'period' ? 'period' : 'ca'
}

const uniqueBy = <T,>(xs: T[]): T[] => {
  const seen = new Set<string>()
  return xs.filter((x) => {
    const k = JSON.stringify(x)
    if (seen.has(k)) return false
    seen.add(k)
    return true
  })
}

/** Gộp hai bộ ràng buộc (bỏ trùng), dùng khi kết hợp yêu cầu gõ chữ với yêu cầu chọn tay. */
export function mergeConstraints(a: OptimizerConstraints, b: OptimizerConstraints): OptimizerConstraints {
  return {
    hard_days_off: [...new Set([...a.hard_days_off, ...b.hard_days_off])],
    hard_time_rules: uniqueBy([...a.hard_time_rules, ...b.hard_time_rules]),
    soft_days_off: uniqueBy([...a.soft_days_off, ...b.soft_days_off]),
    avoid_times: uniqueBy([...a.avoid_times, ...b.avoid_times]),
    per_course: uniqueBy([...a.per_course, ...b.per_course]),
    lecturer_rules: uniqueBy([...a.lecturer_rules, ...b.lecturer_rules]),
    days_count: b.days_count ?? a.days_count,
    pin_sections: uniqueBy([...a.pin_sections, ...b.pin_sections]),
    day_relations: uniqueBy([...a.day_relations, ...b.day_relations]),
    per_course_lecturer: uniqueBy([...a.per_course_lecturer, ...b.per_course_lecturer]),
    fixed_sections: uniqueBy([...a.fixed_sections, ...b.fixed_sections]),
    study_days: b.study_days ?? a.study_days,
    daily_load: b.daily_load ?? a.daily_load,
    course_day_relations: uniqueBy([...a.course_day_relations, ...b.course_day_relations]),
    weights: {
      compact_days: Math.max(a.weights.compact_days, b.weights.compact_days),
      avoid_gaps: Math.max(a.weights.avoid_gaps, b.weights.avoid_gaps),
    },
  }
}