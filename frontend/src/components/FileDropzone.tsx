import { useEffect, useRef, useState } from 'react'
import { Loader2 } from 'lucide-react'

interface Props {
  /** Được gọi khi người dùng bấm nút "Tải lên" (không phải ngay khi chọn file). */
  onFile: (file: File) => void
  loading?: boolean
}

const ALLOWED = ['.xls', '.xlsx', '.csv']
const MAX_MB = 10

// Màu theo mẫu thiết kế (xanh tím nhạt)
const C = {
  main: '#8fa3ff',
  badge: '#99a9ff',
  track: '#d3dbff',
  text: '#7a8ef0',
}
const CARD_SHADOW = 'shadow-[0_10px_30px_rgba(143,163,255,0.45)]'

function formatSize(bytes: number): string {
  return bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

function extOf(name: string): string {
  return (name.split('.').pop() ?? '').toUpperCase().slice(0, 4)
}

export default function FileDropzone({ onFile, loading }: Props) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [isDragging, setIsDragging] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [progress, setProgress] = useState(0)

  // Thanh tiến trình chạy giả khi đang tải: tăng dần tới 90% rồi chờ kết quả
  useEffect(() => {
    if (!loading) {
      setProgress(0)
      return
    }
    setProgress(8)
    const timer = setInterval(() => {
      setProgress((p) => (p < 90 ? p + Math.max(1, Math.round((90 - p) / 8)) : p))
    }, 400)
    return () => clearInterval(timer)
  }, [loading])

  const pick = (f?: File) => {
    if (!f) return
    const ext = '.' + f.name.split('.').pop()?.toLowerCase()
    if (!ALLOWED.includes(ext)) {
      setError(`Định dạng không hỗ trợ. Vui lòng chọn file ${ALLOWED.join(', ')}`)
      return
    }
    if (f.size > MAX_MB * 1024 * 1024) {
      setError(`File quá lớn (tối đa ${MAX_MB}MB)`)
      return
    }
    setError(null)
    setFile(f)
  }

  const openPicker = () => {
    if (!loading) inputRef.current?.click()
  }

  return (
    <div className="w-full max-w-[560px] space-y-5">
      {/* ===== Thẻ file: hiện khi đã chọn file ===== */}
      {file && (
        <div className={`flex items-center gap-5 rounded-xl bg-[#fafbff] p-4 ${CARD_SHADOW}`}>
          <div
            className="flex h-[64px] w-[64px] shrink-0 items-center justify-center rounded-lg text-base font-bold text-white"
            style={{ backgroundColor: C.badge }}
          >
            {extOf(file.name)}
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center justify-between gap-3 text-sm" style={{ color: C.text }}>
              <span className="truncate">{file.name}</span>
              <span className="shrink-0 font-bold">
                {formatSize(file.size)}
                {loading ? ` - ${progress}%` : ''}
              </span>
            </div>
            <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full" style={{ backgroundColor: C.track }}>
              <div
                className="h-full rounded-full transition-all duration-300"
                style={{ width: `${loading ? progress : 0}%`, backgroundColor: C.main }}
              />
            </div>
          </div>
        </div>
      )}

      {/* ===== Khung kéo thả ===== */}
      <div
        role="button"
        tabIndex={0}
        onClick={openPicker}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            openPicker()
          }
        }}
        onDragOver={(e) => {
          e.preventDefault()
          setIsDragging(true)
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={(e) => {
          e.preventDefault()
          setIsDragging(false)
          if (!loading) pick(e.dataTransfer.files[0])
        }}
        className={`flex h-[150px] flex-col items-center justify-center gap-4 rounded-xl border-2 border-dashed bg-[#fafbff] px-4 text-center transition ${CARD_SHADOW} ${
          isDragging ? 'border-[#8fa3ff] bg-white' : 'border-transparent'
        } ${loading ? 'cursor-wait opacity-70' : 'cursor-pointer'}`}
      >
        <p className="text-lg font-bold" style={{ color: C.main }}>
          {isDragging ? 'Thả file vào đây' : 'Kéo thả file vào đây để tải lên'}
        </p>
        <span
          className="rounded-md px-8 py-2 text-sm font-bold text-white"
          style={{ backgroundColor: C.main }}
        >
          {file ? 'Chọn file khác' : 'Chọn file'}
        </span>
        <input
          ref={inputRef}
          type="file"
          accept={ALLOWED.join(',')}
          hidden
          onChange={(e) => {
            pick(e.target.files?.[0])
            e.target.value = ''
          }}
        />
      </div>

      <div className="-mt-3 flex flex-wrap justify-between gap-2 px-1 text-xs" style={{ color: C.text }}>
        <span>Định dạng hỗ trợ: XLS, XLSX, CSV</span>
        <span>Tối đa: {MAX_MB}MB</span>
      </div>

      {error && <p className="rounded-lg bg-white/80 p-2 text-sm text-red-600">{error}</p>}

      <div className="flex justify-end">
        <button
          type="button"
          disabled={!file || loading}
          onClick={() => file && onFile(file)}
          className="inline-flex items-center gap-2 rounded-lg px-8 py-2.5 text-sm font-bold text-white shadow-md transition hover:brightness-95 disabled:cursor-not-allowed disabled:opacity-50"
          style={{ backgroundColor: C.main }}
        >
          {loading && <Loader2 className="h-4 w-4 animate-spin" />}
          Tải lên
        </button>
      </div>
    </div>
  )
}