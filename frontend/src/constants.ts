export interface FieldDef {
  key: string
  label: string
  required: boolean
  hint: string
}

// Khóa trùng với ColumnMapping trong backend/app/schemas/timetable.py.
// Bắt buộc: course_id, section_id, weekday, time (REQUIRED_MAPPING_FIELDS trong validate.py).
export const MAPPING_FIELDS: FieldDef[] = [
  { key: 'course_id', label: 'Mã học phần', required: true, hint: 'VD: INT1001' },
  { key: 'course_name', label: 'Tên học phần', required: false, hint: 'VD: Nhập môn lập trình' },
  { key: 'section_id', label: 'Mã lớp học phần', required: true, hint: 'VD: INT1001-01' },
  { key: 'component', label: 'Loại buổi (LT/BT/TH)', required: false, hint: 'Lý thuyết / Bài tập / Thực hành' },
  { key: 'weekday', label: 'Thứ', required: true, hint: 'VD: 2, 3, ... 7' },
  { key: 'time', label: 'Tiết / ca học', required: true, hint: 'VD: 1,2,3 hoặc 9.10' },
  { key: 'location', label: 'Phòng học', required: false, hint: '' },
  { key: 'lecturer', label: 'Giảng viên', required: false, hint: '' },
  { key: 'delivery', label: 'Hình thức (online/offline)', required: false, hint: '' },
]