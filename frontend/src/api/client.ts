import axios from 'axios'
import type {
  Course,
  OptimizeResponse,
  OptimizerConstraints,
  PreferenceParseResult,
  SheetOption,
  SheetPreview,
  UploadResponse,
} from '../types'
import {
  fromBackendOptimize,
  fromBackendTimetable,
  toBackendTimetable,
  type BackendOptimizeResponse,
  type BackendTimetable,
} from './adapter'
import { mockCourses, mockOptimize, mockParsePreferences, mockUpload } from './mock'

// Mỗi nhóm API có cờ mock riêng vì backend xong từng phần một:
//   VITE_USE_MOCK        = mặc định cho tất cả
//   VITE_MOCK_UPLOAD / VITE_MOCK_PREFERENCES / VITE_MOCK_OPTIMIZE = ghi đè từng nhóm
const GLOBAL_MOCK = import.meta.env.VITE_USE_MOCK === 'true'
const flag = (name: string): boolean => {
  const v = import.meta.env[name]
  return v === undefined || v === '' ? GLOBAL_MOCK : v === 'true'
}
const MOCK_UPLOAD = flag('VITE_MOCK_UPLOAD')
const MOCK_PREFERENCES = flag('VITE_MOCK_PREFERENCES')
const MOCK_OPTIMIZE = flag('VITE_MOCK_OPTIMIZE')

// Backend gắn router với prefix settings.API_PREFIX = "/api" (backend/app/config.py)
const PREFIX: string = import.meta.env.VITE_API_PREFIX ?? '/api'

const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL ?? 'http://localhost:8000',
  timeout: 90_000, // Render gói miễn phí "ngủ", lần gọi đầu có thể mất 30-60 giây
})
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

interface BackendUploadResponse {
  file_id: string
  status: string
  sheet?: string
  sheets: SheetOption[]
  header_row?: number
  headers: string[]
  mapping: Record<string, string | null>
  preview: (Record<string, unknown> | unknown[])[]
}

interface BackendSheetPreview {
  sheet: string
  header_row: number | null
  headers: string[]
  mapping: Record<string, string | null>
  preview: unknown[][]
}

export async function uploadFile(file: File): Promise<UploadResponse> {
  if (MOCK_UPLOAD) {
    await sleep(800)
    return mockUpload
  }
  const fd = new FormData()
  fd.append('file', file)
  const d = (await api.post<BackendUploadResponse>(`${PREFIX}/upload`, fd)).data
  const allHeaders = d.headers ?? []
  const keep = allHeaders.map((h, i) => (h ? i : -1)).filter((i) => i >= 0)
  const headers = keep.map((i) => allHeaders[i])
  // Backend trả preview là mảng các dòng (cùng thứ tự với headers); bỏ các cột có tiêu đề trống
  const preview = (d.preview ?? []).map((row) =>
    Array.isArray(row)
      ? keep.map((i) => (row[i] == null ? '' : String(row[i])))
      : headers.map((h) => {
          const v = (row as Record<string, unknown>)[h]
          return v == null ? '' : String(v)
        }),
  )
  return {
    file_id: d.file_id,
    sheet: d.sheet,
    sheets: d.sheets ?? [],
    header_row: d.header_row,
    headers,
    mapping: d.mapping,
    preview,
  }
}

export async function selectUploadSheet(file_id: string, sheet_name: string): Promise<SheetPreview> {
  const { data } = await api.post<BackendSheetPreview>(`${PREFIX}/upload/sheet`, {
    file_id,
    sheet_name,
  })
  const allHeaders = data.headers ?? []
  const keep = allHeaders.map((header, index) => (header ? index : -1)).filter((index) => index >= 0)
  return {
    sheet: data.sheet,
    header_row: data.header_row,
    headers: keep.map((index) => allHeaders[index]),
    mapping: data.mapping,
    preview: (data.preview ?? []).map((row) =>
      keep.map((index) => (row[index] == null ? '' : String(row[index]))),
    ),
  }
}

export async function confirmMapping(
  file_id: string,
  mapping: Record<string, string | null>,
  opts?: { sheet?: string; header_row?: number },
): Promise<{ courses: Course[] }> {
  if (MOCK_UPLOAD) {
    await sleep(600)
    return { courses: mockCourses }
  }
  // ConfirmRequest (extra="forbid"): file_id, mapping, semester?, sheet_name?, header_row?
  const body: Record<string, unknown> = { file_id, mapping }
  if (opts?.sheet) body.sheet_name = opts.sheet
  if (opts?.header_row != null) body.header_row = opts.header_row
  const res = await api.post<{ timetable: BackendTimetable }>(`${PREFIX}/upload/confirm`, body)
  return { courses: fromBackendTimetable(res.data.timetable) }
}

/**
 * Số buổi học mỗi tuần của môn. Backend chỉ hỗ trợ yêu cầu theo từng môn
 * khi môn có đúng 1 buổi/tuần, và báo AMBIGUOUS nếu không biết số buổi.
 * Nếu các lớp của môn có số buổi khác nhau thì coi là không xác định.
 */
function weeklyMeetingCount(c: Course): number | undefined {
  const counts = [...new Set(c.classes.map((k) => k.sessions.length))]
  return counts.length === 1 && counts[0] >= 1 ? counts[0] : undefined
}

const WEEKDAY_BY_NUMBER = [
  '',
  '',
  'MONDAY',
  'TUESDAY',
  'WEDNESDAY',
  'THURSDAY',
  'FRIDAY',
  'SATURDAY',
  'SUNDAY',
] as const

function normalizedWeekday(day: number | Course['classes'][number]['sessions'][number]['day']) {
  if (typeof day === 'number') return WEEKDAY_BY_NUMBER[day] || null
  return day
}

/**
 * Khớp class SelectedCourse trong backend/app/services/ai/preference_parser.py
 * (extra="forbid" nên không được gửi thêm trường khác).
 */
function toSelectedCourse(c: Course) {
  return {
    course_id: c.course_code,
    course_name: c.course_name.trim() || c.course_code,
    weekly_meeting_count: weeklyMeetingCount(c), // undefined sẽ bị bỏ khỏi JSON
    time_unit: c.time_unit,
    sections: c.classes.map((section) => {
      const confirmed = section.sessions.map((session) => ({
        weekday: normalizedWeekday(session.day),
        has_time: session.periods.length > 0,
      }))
      return {
        section_id: section.class_code,
        lecturer: section.lecturer ?? null,
        confirmed_days: [...new Set(
          confirmed.flatMap((meeting) => meeting.weekday ? [meeting.weekday] : []),
        )],
        schedule_complete:
          confirmed.length > 0 &&
          confirmed.every((meeting) => meeting.weekday !== null && meeting.has_time),
      }
    }),
  }
}

export async function parsePreferences(text: string, courses: Course[]): Promise<PreferenceParseResult> {
  if (MOCK_PREFERENCES) {
    await sleep(500)
    return mockParsePreferences(text, courses)
  }
  return (await api.post(`${PREFIX}/parse-preferences`, { text, selected_courses: courses.map(toSelectedCourse) }))
    .data
}

export async function optimize(
  course_ids: string[],
  constraints: OptimizerConstraints,
  courses: Course[],
): Promise<OptimizeResponse> {
  if (MOCK_OPTIMIZE) {
    await sleep(800)
    return mockOptimize(course_ids, courses)
  }
  // Backend (OptimizeRequest, extra="forbid") cần kèm cả bảng TKB, không chỉ course_ids
  const body = {
    timetable: toBackendTimetable(courses, course_ids),
    course_ids,
    constraints,
    top_k: 5,
  }
  const res = await api.post<BackendOptimizeResponse>(`${PREFIX}/optimize`, body)
  return fromBackendOptimize(res.data)
}