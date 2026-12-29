import { useEffect, useRef, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { X, type LucideIcon } from 'lucide-react'

export function Mark({ size = 34 }: { size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 52 52" fill="none" aria-hidden="true" className="mark">
    <path d="M8 23V8H23M29 44H44V29" stroke="currentColor" strokeWidth="4" />
    <path d="M8 44L44 8" stroke="currentColor" strokeWidth="4.5" />
    <path d="M39 8H44V13" stroke="var(--copper)" strokeWidth="5" strokeLinecap="square" />
  </svg>
}

export function Brand() {
  return <span className="brand"><Mark />Sumiito</span>
}

export function IconButton({ icon: Icon, label, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { icon: LucideIcon; label: string }) {
  return <button type="button" {...props} className={'icon-btn ' + (props.className || '')} aria-label={label} title={label}><Icon size={17} /></button>
}

export function Dialog({ title, close, children, wide = false }: { title: string; close?: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return <dialog ref={ref} className={wide ? 'wide' : ''} aria-label={title}
    onCancel={event => { event.preventDefault(); close?.() }}
    onMouseDown={event => { if (event.target === ref.current) close?.() }}>
    <div className="dialog-inner">
      <header className="dialog-head"><h2>{title}</h2>{close && <IconButton icon={X} label="閉じる" onClick={close} />}</header>
      {children}
    </div>
  </dialog>
}

export function Confirm({ title, children, action, close, confirm }: { title: string; children: ReactNode; action: string; close: () => void; confirm: () => void }) {
  return <Dialog title={title} close={close}>
    <div className="dialog-body">{children}</div>
    <footer className="actions"><button onClick={close}>キャンセル</button><button className="danger" onClick={confirm}>{action}</button></footer>
  </Dialog>
}

export function Switch({ active, label, onClick, disabled }: { active: boolean; label: string; onClick: () => void; disabled?: boolean }) {
  return <button type="button" className="switch" aria-label={label} role="switch" aria-checked={active} onClick={onClick} disabled={disabled}><span /></button>
}
