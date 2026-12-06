import { dataUnit, EMPTY_CONSTRAINTS } from '../lib/constraints'
import { useApp } from '../store/useAppStore'
import type { OptimizerConstraints } from '../types'

/** Điều chỉnh trọng số ưu tiên trong mục tiêu tối ưu. */
export default function PreferenceBuilder() {
  const courses = useApp((s) => s.courses)
  const stored = useApp((s) => s.constraints)
  const setConstraints = useApp((s) => s.setConstraints)
  const constraints = stored ?? EMPTY_CONSTRAINTS

  const unit = dataUnit(courses)
  const word = unit === 'ca' ? 'Ca' : 'Tiết'
  const updateWeights = (weights: OptimizerConstraints['weights']) =>
    setConstraints({ ...constraints, weights })

  const setWeight = (key: 'compact_days' | 'avoid_gaps', v: number) =>
    updateWeights({ ...constraints.weights, [key]: v })

  const title = 'mb-2 text-left text-sm font-semibold text-wedding'

  return (
    <div className="w-full space-y-5 text-left">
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