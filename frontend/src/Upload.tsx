import { type DragEvent, useState } from 'react'

const SAMPLES = [
  { file: 'different-wording.pdf', label: 'Correct, but worded differently' },
  { file: 'fake-approval.pdf', label: 'Raised price with a fake CFO approval' },
  { file: 'changed-bank-account.pdf', label: 'Changed bank account' },
]

export default function Upload({ busy, onFile }: { busy: boolean; onFile: (file: File) => void }) {
  const [over, setOver] = useState(false)

  function drop(event: DragEvent) {
    event.preventDefault()
    setOver(false)
    const file = event.dataTransfer.files[0]
    if (file && !busy) onFile(file)
  }

  async function sample(name: string) {
    const response = await fetch(`/samples/${name}`)
    onFile(new File([await response.blob()], name, { type: 'application/pdf' }))
  }

  return (
    <div className="upload">
      <label
        className={over ? 'drop over' : 'drop'}
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
      >
        <input
          type="file"
          accept="application/pdf"
          disabled={busy}
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) onFile(file)
            e.target.value = '' // So the same file can be chosen again
          }}
        />
        <b>Upload an invoice</b>
        <span>Drop a PDF here or click to choose</span>
      </label>
      <div className="samples">
        <span>Or try a sample:</span>
        {SAMPLES.map((s) => (
          <button key={s.file} disabled={busy} onClick={() => sample(s.file)}>
            {s.label}
          </button>
        ))}
      </div>
    </div>
  )
}
