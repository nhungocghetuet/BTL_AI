import { useMemo } from 'react'
import { dataUnit, EMPTY_CONSTRAINTS } from '../lib/constraints'
import { useApp } from '../store/useAppStore'
import type { OptimizerConstraints, Weekday } from '../types'

const DAYS: { key: Weekday; label: string }[] = [
  { key: 'MONDAY', label: 'Thứ 2' },
  { key: 'TUESDAY', label: 'Thứ 3' },
  { key: 'WEDNESDAY', label: 'Thứ 4' },
  { key: 'THURSDAY', label: 'Thứ 5' },
  { key: 'FRIDAY', label: 'Thứ 6' },
  { key: 'SATURDAY', label: 'Thứ 7' },
  { key: 'SUNDAY', label: 'CN' },
]
const ALL_DAYS: Weekday[] = DAYS.map((d) => d.key)

const SOFT_DAY_WEIGHT = 3
const AVOID_UNIT_WEIGHT = 4

const OFF = 'text-ink'
const ON = 'text-white'

/** Chọn yêu cầu bằng nút bấm, có hiệu lực ngay (không cần AI). */
export default function PreferenceBuilder() {
  const courses = useApp((s) => s.courses)
  const stored = useApp((s) => s.constraints)
  const setConstraints = useApp((s) => s.setConstraints)
  const constraints = stored ?? EMPTY_CONSTRAINTS

  const unit = dataUnit(courses)
  const word = unit === 'ca' ? 'Ca' : 'Tiết'
  const maxUnit = useMemo(() => {
    const used = courses.flatMap((c) => c.classes.flatMap((k) => k.sessions.flatMap((s) => s.periods)))
    const defaultMax = unit === 'ca' ? 4 : 12
    const supportedMax = unit === 'ca' ? 10 : 20
    return Math.min(supportedMax, Math.max(defaultMax, ...used))
  }, [courses, unit])

  const update = (patch: Partial<OptimizerConstraints>) => setConstraints({ ...constraints, ...patch })

  // ---- Ngày nghỉ: chưa chọn -> ưu tiên nghỉ -> bắt buộc nghỉ -> bỏ ----
  const dayState = (d: Weekday): 'none' | 'soft' | 'hard' =>
    constraints.hard_days_off.includes(d) ? 'hard' : constraints.soft_days_off.some((r) => r.day === d) ? 'soft' : 'none'

  const cycleDay = (d: Weekday) => {
    const st = dayState(d)
    const hard = constraints.hard_days_off.filter((x) => x !== d)
    const soft = constraints.soft_days_off.filter((r) => r.day !== d)
    if (st === 'none') update({ hard_days_off: hard, soft_days_off: [...soft, { day: d, weight: SOFT_DAY_WEIGHT }] })
    else if (st === 'soft') update({ hard_days_off: [...hard, d], soft_days_off: soft })
    else update({ hard_days_off: hard, soft_days_off: soft })
  }

  // ---- Ca/tiết muốn tránh (mọi ngày, mọi môn) ----
  const matchesUnit = (a: OptimizerConstraints['avoid_times'][number], n: number) =>
    a.target.time_range?.unit === unit && a.target.time_range.start === n && a.target.time_range.end === n

  const isAvoided = (n: number) => constraints.avoid_times.some((a) => matchesUnit(a, n))

  const toggleUnit = (n: number) => {
    if (isAvoided(n)) {
      update({ avoid_times: constraints.avoid_times.filter((a) => !matchesUnit(a, n)) })
    } else {
      update({
        avoid_times: [
          ...constraints.avoid_times,
          { target: { days: ALL_DAYS, time_range: { unit, start: n, end: n } }, weight: AVOID_UNIT_WEIGHT },
        ],
      })
    }
  }

  const setWeight = (key: 'compact_days' | 'avoid_gaps', v: number) =>
    update({ weights: { ...constraints.weights, [key]: v } })

  const title = 'mb-2 text-left text-sm font-semibold text-wedding'
  const hint = 'ml-1 text-xs font-normal text-ink/60'
  const pill = 'btn-dot text-sm font-medium'

  return (
    <div className="w-full space-y-5 text-left">
      <div>
        <h3 className={title}>
          Ngày muốn nghỉ <span className={hint}>(bấm một lần: ưu tiên nghỉ; hai lần: bắt buộc nghỉ)</span>
        </h3>
        <div className="flex flex-wrap gap-2">
          {DAYS.map((d) => {
            const st = dayState(d.key)
            return (
              <button
                key={d.key}
                type="button"
                onClick={() => cycleDay(d.key)}
                aria-pressed={st !== 'none'}
                title={st === 'hard' ? 'Bắt buộc nghỉ' : st === 'soft' ? 'Ưu tiên nghỉ' : 'Chưa chọn'}
                className={`${pill} ${st === 'none' ? OFF : ON}`}
                data-on={st !== 'none'}
                data-hard={st === 'hard'}
              >
                {d.label}
                {st === 'hard' ? ' (bắt buộc)' : ''}
              </button>
            )
          })}
        </div>
      </div>

      <div>
        <h3 className={title}>
          {word} muốn tránh <span className={hint}>(áp dụng mọi ngày, mọi môn)</span>
        </h3>
        <div className="flex flex-wrap gap-2">
          {Array.from({ length: maxUnit }, (_, i) => i + 1).map((n) => (
            <button
              key={n}
              type="button"
              onClick={() => toggleUnit(n)}
              aria-pressed={isAvoided(n)}
              className={`${pill} ${isAvoided(n) ? ON : OFF}`}
              data-on={isAvoided(n)}
            >
              {word} {n}
            </button>
          ))}
        </div>
      </div>

      <div>
        <h3 className={title}>Mức ưu tiên dồn lịch vào ít ngày: {constraints.weights.compact_days}</h3>
        <input
          type="range"
          min={0}
          max={5}
          step={1}
          value={constraints.weights.compact_days}
          onChange={(e) => setWeight('compact_days', Number(e.target.value))}
          className="w-full accent-wedding"
        />
      </div>

      <div>
        <h3 className={title}>
          Mức ưu tiên hạn chế {word.toLowerCase()} trống giữa các buổi: {constraints.weights.avoid_gaps}
        </h3>
        <input
          type="range"
          min={0}
          max={5}
          step={1}
          value={constraints.weights.avoid_gaps}
          onChange={(e) => setWeight('avoid_gaps', Number(e.target.value))}
          className="w-full accent-wedding"
        />
      </div>
    </div>
  )
}