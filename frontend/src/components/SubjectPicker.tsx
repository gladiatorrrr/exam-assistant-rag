import { SUBJECT_LABEL, type Subject } from '../api'

// Three buttons, one active: used on every page that works on one subject.
export default function SubjectPicker({ value, onChange }: { value: Subject; onChange: (s: Subject) => void }) {
  return (
    <div className="segmented" role="group" aria-label="Subject">
      {(Object.keys(SUBJECT_LABEL) as Subject[]).map((s) => (
        <button key={s} className={value === s ? 'active' : ''} onClick={() => onChange(s)}>
          {SUBJECT_LABEL[s]}
        </button>
      ))}
    </div>
  )
}
