import type {
  Course,
  OptimizeResponse,
  OptimizerConstraints,
  PlacedSession,
  PreferenceIssue,
  PreferenceParseResult,
  TimetableOption,
  UploadResponse,
  Weekday,
} from '../types'
import { EMPTY_CONSTRAINTS, dayLabel, dayToNumber } from '../lib/constraints'
import { findConflicts } from '../lib/timetable'

// ---------- Upload (chưa làm xong api/upload.py) ----------
export const mockUpload: UploadResponse = {
  file_id: 'mock-123',
  sheet: 'Sheet1',
  sheets: [{ name: 'Sheet1', selectable: true, row_count: 3 }],
  headers: ['STT', 'Mã HP', 'Tên học phần', 'Mã LHP', 'Loại', 'Thứ', 'Tiết', 'Phòng', 'Giảng viên', 'Sĩ số'],
  mapping: {
        course_id: 'Mã HP',
    course_name: 'Tên học phần',
    section_id: 'Mã LHP',
    component: 'Loại',
    weekday: 'Thứ',
    time: 'Tiết',
    location: 'Phòng',
    lecturer: null,
    delivery: null,
  },
  preview: [
    ['1', 'INT1001', 'Nhập môn lập trình', 'INT1001-01', 'LT', '2', '1,2,3', 'A101', 'Nguyễn Văn A', '60'],
    ['2', 'INT1001', 'Nhập môn lập trình', 'INT1001-01', 'TH', '4', '7,8', 'LAB2', 'Nguyễn Văn A', '30'],
    ['3', 'MAT1002', 'Giải tích 1', 'MAT1002-02', 'LT', '3', '9.1', 'B203', 'Trần Thị B', '80'],
  ],
}

// 5 môn x 2 lớp, thiết kế để các phương án mẫu không trùng lịch
export const mockCourses: Course[] = [
  {
    course_code: 'INT1001',
    course_name: 'Nhập môn lập trình',
    classes: [
      {
        class_code: 'INT1001-01',
        lecturer: 'Nguyễn Văn A',
        sessions: [
          { type: 'LT', day: 2, periods: [1, 2, 3], room: 'A101' },
          { type: 'TH', day: 4, periods: [7, 8], room: 'LAB2' },
        ],
      },
      {
        class_code: 'INT1001-02',
        lecturer: 'Lê Văn C',
        sessions: [
          { type: 'LT', day: 3, periods: [7, 8, 9], room: 'A102' },
          { type: 'TH', day: 5, periods: [1, 2], room: 'LAB1' },
        ],
      },
    ],
  },
  {
    course_code: 'MAT1002',
    course_name: 'Giải tích 1',
    classes: [
      {
        class_code: 'MAT1002-01',
        lecturer: 'Trần Thị B',
        sessions: [
          { type: 'LT', day: 3, periods: [1, 2, 3], room: 'B203' },
          { type: 'BT', day: 6, periods: [1, 2], room: 'B203' },
        ],
      },
      {
        class_code: 'MAT1002-02',
        lecturer: 'Phạm Văn D',
        sessions: [
          { type: 'LT', day: 2, periods: [7, 8, 9], room: 'B204' },
          { type: 'BT', day: 6, periods: [3, 4], room: 'B204' },
        ],
      },
    ],
  },
  {
    course_code: 'PHY1001',
    course_name: 'Vật lý đại cương',
    classes: [
      { class_code: 'PHY1001-01', sessions: [{ type: 'LT', day: 4, periods: [1, 2, 3], room: 'C301' }] },
      { class_code: 'PHY1001-02', sessions: [{ type: 'LT', day: 6, periods: [7, 8, 9], room: 'C302' }] },
    ],
  },
  {
    course_code: 'ENG1001',
    course_name: 'Tiếng Anh cơ bản',
    classes: [
      { class_code: 'ENG1001-01', sessions: [{ type: 'LT', day: 5, periods: [4, 5, 6], room: 'D101' }] },
      { class_code: 'ENG1001-02', sessions: [{ type: 'LT', day: 7, periods: [1, 2, 3], room: 'D102' }] },
    ],
  },
  {
    course_code: 'POL1001',
    course_name: 'Triết học Mác - Lênin',
    classes: [
      { class_code: 'POL1001-01', sessions: [{ type: 'LT', day: 2, periods: [4, 5, 6], room: 'E201' }] },
      { class_code: 'POL1001-02', sessions: [{ type: 'LT', day: 4, periods: [9, 10, 11], room: 'E202' }] },
    ],
  },
]

// ---------- Parse sở thích (mô phỏng đúng dạng JSON của backend) ----------
const DAY_BY_NUM: Record<string, Weekday> = {
  '2': 'MONDAY',
  '3': 'TUESDAY',
  '4': 'WEDNESDAY',
  '5': 'THURSDAY',
  '6': 'FRIDAY',
  '7': 'SATURDAY',
}

/** Bản mô phỏng đơn giản bằng từ khóa, chỉ để dựng và thử giao diện. */
export function mockParsePreferences(text: string, courses: Course[] = []): PreferenceParseResult {
  const normalize = (value: string) =>
    value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim()
  const t = normalize(text)
  const c: OptimizerConstraints = structuredClone(EMPTY_CONSTRAINTS)
  const soft = /neu duoc|uu tien/.test(t)
  const strength = soft ? 'soft' : 'hard'
  const weight = soft ? 3 : null
  const issues: PreferenceIssue[] = []
  const mentionedCourses = courses.filter(
    (course) =>
      t.includes(normalize(course.course_code)) ||
      t.includes(normalize(course.course_name)),
  )

  for (const m of t.matchAll(/(uu tien nghi|khong hoc|tranh|nghi)\s*(?:vao\s*)?(?:thu\s*([2-7])|(chu nhat))/g)) {
    const day: Weekday = m[3] ? 'SUNDAY' : DAY_BY_NUM[m[2]]
    const precedingText = t.slice(Math.max(0, m.index - 24), m.index)
    const softDay =
      m[1] === 'uu tien nghi' ||
      /(neu duoc|neu co the|uu tien|mong|thich)\s+(?:thi\s+)?$/.test(precedingText)
    if (m[1] === 'khong hoc' || (m[1] === 'nghi' && !softDay)) c.hard_days_off.push(day)
    else c.soft_days_off.push({ day, weight: 3 })
  }
  const timeAvoid = (start: number, end: number) =>
    c.avoid_times.push({ target: { days: [], time_range: { unit: 'period', start, end } }, weight: 3 })
  if (/(tranh|khong hoc|han che)\s*(buoi\s*)?sang/.test(t)) timeAvoid(1, 6)
  if (/(tranh|khong hoc|han che)\s*(buoi\s*)?chieu/.test(t)) timeAvoid(7, 12)
  const timetableUnits = new Set(
    courses
      .map((course) => course.time_unit)
      .filter((unit): unit is 'period' | 'ca' => unit === 'period' || unit === 'ca'),
  )
  for (const m of t.matchAll(/(khong hoc|tranh|han che|khong thich)\s*(tiet|ca)\s*(\d{1,2})(?:\s*(?:den|-)\s*(\d{1,2})|[ ,]+\s*(\d{1,2}))?/g)) {
    const unit: 'ca' | 'period' = m[2] === 'ca' ? 'ca' : 'period'
    if (timetableUnits.size !== 1 || !timetableUnits.has(unit)) {
      issues.push({
        code: 'UNIT_MISMATCH',
        message: 'Đơn vị thời gian trong yêu cầu phải khớp đơn vị thời khóa biểu.',
        source_text: m[0],
      })
      continue
    }
    const start = Number(m[3])
    const end = Number(m[4] ?? m[5] ?? m[3])
    const target = { days: [], time_range: { unit, start, end } }
    if (m[1] === 'khong hoc') c.hard_time_rules.push({ mode: 'avoid', target })
    else c.avoid_times.push({ target, weight: 3 })
  }
  if (/don|it ngay|tap trung/.test(t)) c.weights.compact_days = 3
  if (/trong|lien mach|lien tuc/.test(t)) c.weights.avoid_gaps = 3

  const daysCount = t.match(/(?:(toi da|it nhat|dung|chinh xac)\s+)?(\d+)\s+ngay/)
  if (daysCount) {
    const count = Number(daysCount[2])
    c.days_count = {
      min_days: daysCount[1] === 'toi da' ? null : count,
      max_days: daysCount[1] === 'it nhat' ? null : count,
      strength,
      weight,
    }
  }

  const loadMatches = [...t.matchAll(/moi ngay\s+(toi da|it nhat)\s+(\d+)\s+(tiet|ca)/g)]
  if (loadMatches.length) {
    const unit = loadMatches[0][3] === 'ca' ? 'ca' : 'period'
    const matchingLoads = loadMatches.filter(
      (match) => (match[3] === 'ca' ? 'ca' : 'period') === unit,
    )
    const minimum = matchingLoads.find((match) => match[1] === 'it nhat')
    const maximum = matchingLoads.find((match) => match[1] === 'toi da')
    c.daily_load = {
      unit,
      min_per_day: minimum ? Number(minimum[2]) : null,
      max_per_day: maximum ? Number(maximum[2]) : null,
      strength,
      weight,
    }
  }

  for (const course of courses) {
    for (const section of course.classes) {
      if (t.includes(normalize(section.class_code))) {
        c.pin_sections.push({
          course_id: course.course_code,
          section_id: section.class_code,
        })
      }
    }
  }

  if (/(thay|co|giang vien)/.test(t) && /(tranh|hoc voi|uu tien)/.test(t)) {
    const lecturerMatches = courses.flatMap((course) =>
      course.classes.flatMap((section) => {
        const lecturer = section.lecturer?.trim()
        if (!lecturer) return []
        const surname = normalize(lecturer).split(/\s+/).pop() ?? ''
        return surname && t.includes(surname) ? [lecturer] : []
      }),
    )
    const uniqueLecturers = [
      ...new Map(lecturerMatches.map((lecturer) => [normalize(lecturer), lecturer])).values(),
    ]
    if (uniqueLecturers.length === 1) {
      c.lecturer_rules.push({
        course_id: mentionedCourses.length === 1 ? mentionedCourses[0].course_code : '*',
        lecturer: uniqueLecturers[0],
        mode: /tranh|khong hoc voi/.test(t) ? 'avoid' : 'prefer',
        strength,
        weight,
      })
    }
  }

  if (/(cung ngay|chung ngay)/.test(t)) {
    const relationCourses = mentionedCourses.map((course) => course.course_code)
    if (relationCourses.length >= 2) {
      c.day_relations.push({
        courses: relationCourses,
        relation: /khong hoc chung ngay|dung hoc chung ngay/.test(t)
          ? 'different_day'
          : 'same_day',
        strength,
        weight,
      })
    }
  }

  const understood =
    c.hard_days_off.length +
    c.hard_time_rules.length +
      c.soft_days_off.length +
      c.avoid_times.length +
      c.lecturer_rules.length +
      Number(c.days_count !== null) +
      c.pin_sections.length +
      Number(c.daily_load !== null) +
      c.day_relations.length +
      c.weights.compact_days +
      c.weights.avoid_gaps >
    0
  if (!understood && issues.length === 0) {
    issues.push(
        {
          code: 'UNSUPPORTED',
          message:
            'Chưa hiểu yêu cầu này. (Bản mô phỏng chỉ nhận các câu như "không học thứ 7", "tránh buổi sáng", "học dồn vào ít ngày".)',
          source_text: text,
        },
      )
  }
  return { status: issues.length ? 'needs_clarification' : 'ok', constraints: c, issues }
}

// ---------- Optimize (chưa làm api/optimize.py) ----------
export function mockOptimize(selected: string[], courses: Course[]): OptimizeResponse {
  const chosen = courses.filter((c) => selected.includes(c.course_code) && c.classes.length > 0)
  const seen = new Set<string>()
  const options: TimetableOption[] = []
  if (chosen.length === 0) return { options, stats: { solve_ms: 0, status: 'MOCK', num_vars: 0 } }

  for (let k = 0; k < 5; k++) {
    let combinationIndex = k
    const picks = chosen.map((course) => {
      const classIndex = combinationIndex % course.classes.length
      combinationIndex = Math.floor(combinationIndex / course.classes.length)
      return { course, cls: course.classes[classIndex] }
    })
    const key = picks.map((p) => p.cls.class_code).join('|')
    if (seen.has(key)) continue
    seen.add(key)

    const sessions: PlacedSession[] = picks.flatMap(({ course, cls }) =>
      cls.sessions.map((s) => ({
        ...s,
        course_code: course.course_code,
        course_name: course.course_name,
        class_code: cls.class_code,
      })),
    )
    const days = [...new Set(sessions.map((s) => dayToNumber(s.day)))].sort((a, b) => a - b)
    const allPeriods = sessions.flatMap((s) => s.periods)
    const conflicts = findConflicts(sessions).length
    options.push({
      score: 100 - options.length * 6,
      chosen: picks.map((p) => ({ course_code: p.course.course_code, class_code: p.cls.class_code })),
      sessions,
      explanation: [
        conflicts === 0 ? 'Không có buổi nào trùng lịch.' : `Có ${conflicts} cặp buổi trùng lịch.`,
        `Học trong ${days.length} ngày: ${days.map(dayLabel).join(', ')}.`,
        `Tiết sớm nhất là ${Math.min(...allPeriods)}, muộn nhất là ${Math.max(...allPeriods)}.`,
        '(Dữ liệu mô phỏng, chưa phải kết quả của bộ tối ưu CP-SAT.)',
      ],
    })
  }
  return { options, stats: { solve_ms: 120, status: 'MOCK', num_vars: chosen.length * 2 } }
}