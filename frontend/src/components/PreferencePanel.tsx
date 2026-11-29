import { useState } from 'react'
import { AlertCircle, Loader2, Sparkles, X } from 'lucide-react'
import { parsePreferences } from '../api/client'
import { buildChips, dataUnit, ISSUE_LABEL, mergeConstraints } from '../lib/constraints'
import PreferenceBuilder from './PreferenceBuilder'
import { getErrorMessage } from '../lib/errors'
import { useApp } from '../store/useAppStore'

export default function PreferencePanel() {
  const courses = useApp((s) => s.courses)
  const selected = useApp((s) => s.selected)
  const constraints = useApp((s) => s.constraints)
  const issues = useApp((s) => s.issues)
  const setParsed = useApp((s) => s.setParsed)
  const setConstraints = useApp((s) => s.setConstraints)

  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const chips = buildChips(constraints, courses)

  const analyze = async () => {
    const value = text.trim()
    if (!value || busy) return
    setBusy(true)
    setError(null)
    try {
      // Chỉ gửi các môn đã chọn để prompt nhỏ, tránh lỗi 413
      const chosen = courses.filter((c) => selected.includes(c.course_code))
            // Dữ liệu chia theo ca: đổi "sáng/chiều" thành ca cụ thể để AI không bị mơ hồ
      // (giả định: ca 1-2 là buổi sáng, ca 3-4 là buổi chiều; sửa nếu khác)
      const prepared =
        dataUnit(courses) === 'ca'
          ? value
              .replace(/(buổi\s+)?sáng/gi, 'ca 1 đến ca 2')
              .replace(/(buổi\s+)?chiều/gi, 'ca 3 đến ca 4')
          : value
      const r = await parsePreferences(prepared, chosen)
      setParsed({ ...r, constraints: mergeConstraints(constraints, r.constraints) })
    } catch (e) {
      setError(getErrorMessage(e, 'Không phân tích được yêu cầu. Vui lòng thử lại.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="space-y-3">
      <h2 className="flex items-center gap-2 font-semibold text-wedding">
        <Sparkles className="h-4 w-4 text-wind" /> Yêu cầu của bạn
      </h2>

            <div className="card-dot">
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) analyze()
          }}
          rows={4}
          maxLength={2000}
          placeholder="Ví dụ: Mình muốn nghỉ thứ 7, không học ca 1, Giải tích 1 chỉ học buổi sáng..."
          className="block w-full resize-none rounded-xl bg-transparent px-3 py-2.5 text-sm text-ink outline-none placeholder:text-ink/50"
        />
      </div>

      <PreferenceBuilder />

      <button type="button" onClick={analyze} disabled={!text.trim() || busy} className="btn w-full">
        {busy && <Loader2 className="h-4 w-4 animate-spin" />}
        Phân tích yêu cầu
      </button>

      {error && <p className="rounded-lg border border-red-300 bg-red-50 p-2 text-sm text-red-700">{error}</p>}

      {issues.length > 0 && (
        <ul className="space-y-1.5 rounded-lg border border-amber-300 bg-amber-50 p-2 text-sm text-amber-900">
          {issues.map((it, i) => (
            <li key={i} className="flex gap-2">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                <b>{ISSUE_LABEL[it.code] ?? it.code}:</b> {it.message}
                {it.source_text && <i className="block text-xs opacity-80">"{it.source_text}"</i>}
              </span>
            </li>
          ))}
        </ul>
      )}

      {chips.length > 0 && (
        <div>
          <p className="mb-1.5 text-xs text-ink/70">
            {' '}
            <span className="rounded bg-wedding px-1.5 py-0.5 text-white">Xanh đậm: bắt buộc</span>{' '}
            <span className="rounded border border-tranquil bg-celestia px-1.5 py-0.5">Xanh nhạt: ưu tiên (mức 1–5)</span>
          </p>
          <div className="flex flex-wrap gap-1.5">
            {chips.map((c) => (
              <span
                key={c.id}
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs transition ${
                  c.kind === 'hard'
                    ? 'border-wedding bg-wedding text-white hover:bg-king'
                    : 'border-tranquil bg-celestia text-ink hover:bg-mint'
                }`}
              >
                {c.label}
                {c.weight !== undefined && <span className="opacity-75">(mức {c.weight}/5)</span>}
                <button
                  type="button"
                  aria-label={`Bỏ: ${c.label}`}
                  onClick={() => setConstraints(c.remove(constraints))}
                  className="rounded-full p-0.5 hover:bg-white/40"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
          </div>
        </div>
      )}
    </section>
  )
}