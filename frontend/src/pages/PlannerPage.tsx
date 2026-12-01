import { AlertCircle, ArrowLeft, CalendarDays, Loader2, Search, Wand2, X } from 'lucide-react'
import { useState } from 'react'
import { Navigate, useNavigate } from 'react-router-dom'
import { optimize } from '../api/client'
import ExplanationBox from '../components/ExplanationBox'
import PreferencePanel from '../components/PreferencePanel'
import TimetableGrid from '../components/TimetableGrid'
import { getErrorMessage } from '../lib/errors'
import { useApp } from '../store/useAppStore'
import { dataUnit } from '../lib/constraints'

// Bỏ dấu và chữ hoa để tìm kiếm tiếng Việt dễ hơn: "Giải tích" khớp với "giai tich"
const norm = (s: string) =>
  s
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/đ/gi, 'd')
    .toLowerCase()
export default function PlannerPage() {
  const navigate = useNavigate()
  const courses = useApp((s) => s.courses)
  const selected = useApp((s) => s.selected)
  const constraints = useApp((s) => s.constraints)
  const options = useApp((s) => s.options)
  const stats = useApp((s) => s.stats)
  const activeIdx = useApp((s) => s.activeIdx)
  const hasRun = useApp((s) => s.hasRun)
  const loading = useApp((s) => s.loading)
  const optimizeError = useApp((s) => s.optimizeError)
  const toggleCourse = useApp((s) => s.toggleCourse)
  const selectAll = useApp((s) => s.selectAll)
  const setResult = useApp((s) => s.setResult)
  const setActiveIdx = useApp((s) => s.setActiveIdx)
  const setLoading = useApp((s) => s.setLoading)
  const setOptimizeError = useApp((s) => s.setOptimizeError)
  const reset = useApp((s) => s.reset)

  const [slow, setSlow] = useState(false)
  const [query, setQuery] = useState('')

  if (courses.length === 0) return <Navigate to="/" replace />
  const q = norm(query.trim())
  const filtered = q
    ? courses.filter((c) => norm(c.course_name).includes(q) || norm(c.course_code).includes(q))
    : courses

  // Khi đang tìm kiếm thì "Chọn tất cả / Bỏ chọn" chỉ tác động lên các môn đang hiển thị
  const setFiltered = (on: boolean) => {
    if (!q) {
      selectAll(on)
      return
    }
    filtered.forEach((c) => {
      if (selected.includes(c.course_code) !== on) toggleCourse(c.course_code)
    })
  }
  const run = async () => {
    setLoading(true)
    setOptimizeError(null)
    setSlow(false)
    // Gói miễn phí của Render "ngủ" khi không có người dùng, request đầu có thể mất 30-60 giây
    const timer = setTimeout(() => setSlow(true), 8000)
    try {
      setResult(await optimize(selected, constraints, courses))
    } catch (e) {
      setOptimizeError(getErrorMessage(e, 'Không tạo được thời khóa biểu. Vui lòng thử lại.'))
    } finally {
      clearTimeout(timer)
      setSlow(false)
      setLoading(false)
    }
  }

  const active = options[activeIdx] ?? options[0]

  return (
       <div className="min-h-screen bg-[#b9c6ff] lg:grid lg:h-screen lg:grid-cols-[480px_1fr]">
      {/* ===== Cột trái: chọn môn + yêu cầu ===== */}
      <aside className="space-y-5 border-r-2 border-[#8fa3ff] p-4 lg:overflow-y-auto">
        <button
          type="button"
          onClick={() => {
            reset()
            navigate('/')
          }}
          className="btn btn-sm"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Tải file khác
        </button>

                <section>
          <div className="mb-2 flex items-center justify-between gap-2">
            <h2 className="font-semibold text-wedding">
              Môn học ({selected.length}/{courses.length})
            </h2>
            <div className="flex gap-1.5">
              <button type="button" onClick={() => setFiltered(true)} className="btn btn-sm">
                {q ? 'Chọn kết quả' : 'Chọn tất cả'}
              </button>
              <button type="button" onClick={() => setFiltered(false)} className="btn btn-sm">
                {q ? 'Bỏ kết quả' : 'Bỏ chọn'}
              </button>
            </div>
          </div>

          <div className="mb-1">
            <div className="card-dot">
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink/50" />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Tìm môn theo tên hoặc mã..."
                  className="block w-full rounded-xl bg-transparent py-2.5 pl-9 pr-9 text-sm text-ink outline-none placeholder:text-ink/50"
                />
                {query && (
                  <button
                    type="button"
                    aria-label="Xóa tìm kiếm"
                    onClick={() => setQuery('')}
                    className="absolute right-2 top-1/2 -translate-y-1/2 rounded-full p-1 text-ink/60 hover:bg-mint"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>
          </div>
          {q && (
            <p className="mb-1.5 text-xs text-ink/70">
              Tìm thấy {filtered.length} môn
            </p>
          )}

          <div className="card-dot">
            <ul className="m-0.5 max-h-64 space-y-1 overflow-y-auto rounded-[0.6rem] p-2 [scrollbar-color:#7a8bbf_transparent] [scrollbar-width:thin]">
              {filtered.length === 0 && (
                <li className="p-3 text-center text-sm text-ink/60">Không tìm thấy môn nào.</li>
              )}
              {filtered.map((c) => (
                <li key={c.course_code}>
                  <label className="row-hover flex cursor-pointer items-start gap-2 rounded-md p-2 text-sm">
                    <input
                      type="checkbox"
                      checked={selected.includes(c.course_code)}
                      onChange={() => toggleCourse(c.course_code)}
                      className="mt-0.5"
                    />
                    <span>
                      <span className="font-medium">{c.course_name}</span>
                      <span className="block text-xs text-ink/60">
                        {c.course_code} · {c.classes.length} lớp
                      </span>
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          </div>
        </section>
        <PreferencePanel />

        <button
          type="button"
          onClick={run}
          disabled={loading || selected.length === 0}
          className="btn btn-primary w-full py-2.5"
        >
          {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Wand2 className="h-4 w-4" />}
          Tạo thời khóa biểu
        </button>
        {selected.length === 0 && <p className="text-center text-xs text-ink/60">Hãy chọn ít nhất 1 môn học.</p>}
      </aside>

      {/* ===== Cột phải: kết quả ===== */}
      <main className="space-y-4 p-4 lg:overflow-auto">
        {loading && (
          <div className="card flex flex-col items-center gap-3 p-12 text-center">
            <Loader2 className="h-10 w-10 animate-spin text-bird" />
            <p className="font-medium text-wedding">Đang tìm thời khóa biểu tốt nhất...</p>
            {slow && (
              <p className="max-w-md text-sm text-ink/70">
                Đang đánh thức máy chủ (gói miễn phí có thể mất 30–60 giây cho lần gọi đầu tiên), vui lòng chờ thêm...
              </p>
            )}
          </div>
        )}

        {!loading && optimizeError && (
          <div className="flex gap-3 rounded-xl border border-red-300 bg-red-50 p-4 text-sm text-red-700">
            <AlertCircle className="mt-0.5 h-5 w-5 shrink-0" />
            <div>
              <p className="font-medium">{optimizeError}</p>
              <p className="mt-1 text-red-600">
                Nếu báo không có phương án thỏa mãn: thử bỏ bớt yêu cầu bắt buộc hoặc chọn ít môn hơn.
              </p>
            </div>
          </div>
        )}

        {!loading && !optimizeError && !hasRun && (
          <div className="card flex flex-col items-center gap-2 border-dashed p-12 text-center text-ink/70">
            <CalendarDays className="h-10 w-10 text-bird" />
            <p>Chọn môn học, nhập yêu cầu (nếu có) rồi bấm "Tạo thời khóa biểu".</p>
          </div>
        )}

        {!loading && !optimizeError && hasRun && options.length === 0 && (
          <div className="rounded-xl border border-amber-300 bg-amber-50 p-6 text-center text-amber-900">
            Không có phương án nào thỏa mãn. Hãy nới bớt yêu cầu bắt buộc hoặc chọn ít môn hơn.
          </div>
        )}

        {!loading && active && (
          <>
            <div className="flex flex-wrap gap-2">
              {options.map((o, i) => (
                <button
                  key={i}
                  type="button"
                  onClick={() => setActiveIdx(i)}
                  className={`btn ${i === activeIdx ? 'btn-active' : ''}`}
                >
                  Phương án {i + 1} · {o.score} điểm
                </button>
              ))}
            </div>
            <TimetableGrid sessions={active.sessions} unit={dataUnit(courses)} />
            <ExplanationBox option={active} stats={stats} />
          </>
        )}
      </main>
    </div>
  )
}