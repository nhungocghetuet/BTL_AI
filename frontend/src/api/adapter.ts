import { dayToNumber } from '../lib/constraints'
import type { ClassGroup, Course, OptimizeResponse, PlacedSession, Session, SessionType, TimetableOption } from '../types'

/**
 * Đổi giữa dữ liệu của giao diện (course_code / classes / sessions)
 * và dữ liệu backend (backend/app/schemas/timetable.py: courses / sections / meetings).
 */

// ===== Backend types (chỉ những trường frontend dùng) =====
interface BackendMeeting {
  periods?: number[]
  weekday: number | null
  start_unit: number | null
  end_unit: number | null
  time_unit: 'period' | 'ca' | 'clock'
  location?: string | null
  delivery?: string
  schedule_confirmed?: boolean
  component?: string
}
interface BackendSection {
  section_id: string
  course_id: string
  course_name: string
  meetings: BackendMeeting[]
  lecturer?: string | null
  parent_section_id?: string | null
}
export interface BackendTimetable {
  semester?: string | null
  time_unit: 'period' | 'ca' | 'clock'
  courses: { course_id: string; course_name: string; sections: BackendSection[] }[]
}
interface BackendSchedule {
  status: string
  penalty: number | null
  selected_sections: BackendSection[]
  warnings: string[]
  explanation?: string[]
  solve_time_seconds: number
}
export interface BackendOptimizeResponse {
  schedules: BackendSchedule[]
  requested_k: number
  status: string
  complete: boolean
  exhausted: boolean
  total_solve_time_seconds: number
}

// Tách các tiết liền nhau, ví dụ [1,2,3,7,8] -> [[1,3],[7,8]]
function runs(periods: number[]): [number, number][] {
  const sorted = [...new Set(periods)].filter((p) => Number.isFinite(p)).sort((a, b) => a - b)
  const out: [number, number][] = []
  for (const p of sorted) {
    const last = out[out.length - 1]
    if (last && p === last[1] + 1) last[1] = p
    else out.push([p, p])
  }
  return out
}

/** Giao diện -> TimetableData của backend (chỉ gồm các môn đã chọn). */
export function toBackendTimetable(courses: Course[], selected: string[]): BackendTimetable {
  const chosen = new Set(selected)
  const out: BackendTimetable['courses'] = []
  for (const c of courses) {
    if (!chosen.has(c.course_code)) continue
    const sections: BackendSection[] = []
    for (const k of c.classes) {
      const meetings: BackendMeeting[] = []
      for (const s of k.sessions) {
        const day = dayToNumber(s.day)
        if (!(day >= 2 && day <= 8)) continue
        for (const [start, end] of runs(s.periods)) {
          meetings.push({
            weekday: day,
            start_unit: start,
            end_unit: end,
            time_unit: c.time_unit ?? 'period',
            location: s.room ?? null,
            delivery: 'unknown',
            schedule_confirmed: true,
            component: s.type,
          })
        }
      }
      if (meetings.length === 0) continue // backend yêu cầu mỗi lớp có ít nhất 1 buổi
      sections.push({
        section_id: k.class_code,
        course_id: c.course_code,
        course_name: c.course_name.trim() || c.course_code,
        meetings,
        lecturer: k.lecturer ?? null,
      })
    }
    if (sections.length > 0) out.push({ course_id: c.course_code, course_name: c.course_name.trim() || c.course_code, sections })
  }
  const unit = courses.find((c) => chosen.has(c.course_code))?.time_unit ?? 'period'
  return { time_unit: unit, courses: out }
}

const TYPES: SessionType[] = ['LT', 'BT', 'TH']

/** OptimizeResponse của backend -> dạng giao diện đang dùng. */
export function fromBackendOptimize(r: BackendOptimizeResponse): OptimizeResponse {
  const options: TimetableOption[] = (r.schedules ?? []).map((sch) => {
    const sessions: PlacedSession[] = []
    for (const sec of sch.selected_sections) {
      for (const m of sec.meetings) {
        if (m.weekday == null || m.start_unit == null || m.end_unit == null) continue
        const periods: number[] = []
        for (let p = m.start_unit; p <= m.end_unit; p++) periods.push(p)
        sessions.push({
          type: (TYPES as string[]).includes(m.component ?? '') ? (m.component as SessionType) : 'LT',
          day: m.weekday,
          periods,
          room: m.location ?? undefined,
          course_code: sec.course_id,
          course_name: sec.course_name,
          class_code: sec.section_id,
        })
      }
    }
    return {
      score: sch.penalty ?? 0,
      chosen: sch.selected_sections.map((s) => ({ course_code: s.course_id, class_code: s.section_id })),
      sessions,
      explanation: sch.explanation?.length ? sch.explanation : (sch.warnings ?? []),
    }
  })
  return {
    options,
    stats: { solve_ms: Math.round((r.total_solve_time_seconds ?? 0) * 1000), status: r.status },
  }
}

function toSessions(meetings: BackendMeeting[]): Session[] {
  const sessions: Session[] = []
  for (const m of meetings) {
    if (m.weekday == null) continue
    let periods: number[] = []
    if (m.periods && m.periods.length > 0) periods = [...m.periods]
    else if (m.start_unit != null && m.end_unit != null) {
      for (let p = m.start_unit; p <= m.end_unit; p++) periods.push(p)
    }
    if (periods.length === 0) continue // buổi chưa rõ tiết (online, chưa xác nhận...)
    sessions.push({
      type: (TYPES as string[]).includes(m.component ?? '') ? (m.component as SessionType) : 'LT',
      day: m.weekday,
      periods,
      room: m.location ?? undefined,
    })
  }
  return sessions
}

/**
 * TimetableData của backend (kết quả /api/upload/confirm) -> danh sách môn của giao diện.
 *
 * Backend tách lớp thực hành thành lớp con (parent_section_id), ví dụ INT1001_01 (LT)
 * và INT1001_01.1 (TH). Sinh viên phải học CẢ lớp cha lẫn một lớp con, nên ở đây ghép
 * lớp cha với từng lớp con thành một "lớp" hoàn chỉnh để bộ tối ưu chọn đúng.
 */
export function fromBackendTimetable(t: BackendTimetable): Course[] {
  return t.courses.map((c) => {
    const byId = new Map(c.sections.map((s) => [s.section_id, s]))
    const childrenOf = new Map<string, BackendSection[]>()
    for (const s of c.sections) {
      if (s.parent_section_id && byId.has(s.parent_section_id)) {
        const list = childrenOf.get(s.parent_section_id) ?? []
        list.push(s)
        childrenOf.set(s.parent_section_id, list)
      }
    }
    const classes: ClassGroup[] = []
    for (const s of c.sections) {
      if (s.parent_section_id && byId.has(s.parent_section_id)) continue // lớp con: đã ghép vào lớp cha
      const kids = childrenOf.get(s.section_id) ?? []
      if (kids.length === 0) {
        classes.push({ class_code: s.section_id, lecturer: s.lecturer ?? undefined, sessions: toSessions(s.meetings) })
      } else {
        for (const k of kids) {
          classes.push({
            class_code: k.section_id,
            lecturer: k.lecturer ?? s.lecturer ?? undefined,
            sessions: [...toSessions(s.meetings), ...toSessions(k.meetings)],
          })
        }
      }
    }
    return { course_code: c.course_id, course_name: c.course_name, time_unit: t.time_unit, classes }
  })
}