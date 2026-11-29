/**
 * Màu các môn học trên lưới TKB, theo bảng màu:
 * #405b96 xanh dương · #19575b mòng két · #649a66 xanh lá · #1d2643 navy
 * · #7a8bbf tím xanh · #ecd399 vàng kem. Quá 8 môn thì quay vòng.
 */
export interface CourseColor {
  bg: string
  border: string
  text: string
}

export const COURSE_COLORS: CourseColor[] = [
  { bg: '#405b96', border: '#1d2643', text: '#ffffff' }, // xanh dương
  { bg: '#ecd399', border: '#b89a4a', text: '#1d2643' }, // vàng kem
  { bg: '#19575b', border: '#0f3a3d', text: '#ffffff' }, // mòng két
  { bg: '#7a8bbf', border: '#405b96', text: '#1d2643' }, // tím xanh
  { bg: '#649a66', border: '#3f6d41', text: '#ffffff' }, // xanh lá
  { bg: '#1d2643', border: '#0c1224', text: '#ffffff' }, // navy
  { bg: '#8db38f', border: '#3f6d41', text: '#1d2643' }, // xanh lá nhạt
  { bg: '#a9b6e3', border: '#405b96', text: '#1d2643' }, // tím xanh nhạt
]